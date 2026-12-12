// Voice notes, images and files in a chat (22 Nov: so Element X is not needed to hear or see
// them). In an encrypted room a file is encrypted on its own (AES-CTR, the key in the message, which is
// itself end-to-end encrypted): this browser downloads the ciphertext through Logos and decrypts it
// here, as Element does. Nothing readable passes through the server (but for an iPhone photo this browser cannot
// show: it is handed to the dashboard to be made a JPEG, below). Sending works the same way back.
import { h, icon, ICONS, api } from './util.js';

const b64 = (bytes) => btoa(String.fromCharCode(...new Uint8Array(bytes)));
const unb64 = (s) => Uint8Array.from(atob(String(s).replace(/-/g, '+').replace(/_/g, '/') + '='.repeat((4 - (String(s).length % 4)) % 4)), (c) => c.charCodeAt(0));
const unpad = (s) => s.replace(/=+$/, '');

// Web Crypto is there on a secure page only (HTTPS or localhost): say so rather than "reading 'importKey' of undefined".
const subtle = () => {
  if (!(globalThis.crypto && globalThis.crypto.subtle)) throw new Error('Chat encryption needs HTTPS or localhost.');
  return globalThis.crypto.subtle;
};

// The Matrix attachment format (v2): AES-256-CTR, the key as a JWK, a 16-byte counter block whose last
// 8 bytes start at zero, and the SHA-256 of the ciphertext.
export async function decryptAttachment(data, file) {
  const want = file && file.hashes && file.hashes.sha256;
  if (!want) throw new Error('no hash');
  const got = unpad(b64(await subtle().digest('SHA-256', data)));
  if (got !== unpad(want)) throw new Error('the file does not match its hash');
  const key = await subtle().importKey('jwk', { ...file.key, key_ops: ['encrypt', 'decrypt'] }, { name: 'AES-CTR' }, false, ['decrypt']);
  return subtle().decrypt({ name: 'AES-CTR', counter: unb64(file.iv), length: 64 }, key, data);
}

export async function encryptAttachment(data) {
  const key = await subtle().generateKey({ name: 'AES-CTR', length: 256 }, true, ['encrypt', 'decrypt']);
  const iv = new Uint8Array(16);
  crypto.getRandomValues(iv.subarray(0, 8));
  const cipher = await subtle().encrypt({ name: 'AES-CTR', counter: iv, length: 64 }, key, data);
  const jwk = await subtle().exportKey('jwk', key);
  return {
    data: cipher,
    file: { v: 'v2', key: { kty: 'oct', key_ops: ['encrypt', 'decrypt'], alg: 'A256CTR', k: jwk.k, ext: true },
      iv: unpad(b64(iv)), hashes: { sha256: unpad(b64(await subtle().digest('SHA-256', cipher))) } },
  };
}

// Fetching: through the dashboard (the Matrix pass-through), with the Matrix login of this browser.
const cache = new Map();                       // mxc -> Promise<object URL>
async function download(c, mxc) {
  const url = c.mxcUrlToHttp(mxc, undefined, undefined, undefined, false, true, true);
  if (!url) throw new Error('no address');
  const r = await fetch(url, { headers: { Authorization: `Bearer ${c.getAccessToken()}` }, credentials: 'same-origin' });
  if (!r.ok) throw new Error(`HTTP ${r.status}`);
  return r.arrayBuffer();
}
// An object URL for the file in a message's content (encrypted: content.file; plain: content.url).
// ``raw``: the file as it was sent (an iPhone photo is otherwise made a JPEG for this browser, if it cannot show it).
export function mediaUrl(c, content, thumb = false, { raw = false } = {}) {
  const enc = thumb ? (content.info && content.info.thumbnail_file) || content.file : content.file;
  const plain = thumb ? (content.info && content.info.thumbnail_url) || content.url : content.url;
  const mxc = enc ? enc.url : plain;
  if (!mxc) return Promise.reject(new Error('no file'));
  const key = raw ? `${mxc}#raw` : mxc;
  if (!cache.has(key)) {
    cache.set(key, (async () => {
      let data = await download(c, mxc);
      if (enc) data = await decryptAttachment(data, enc);
      const type = (thumb && content.info && content.info.thumbnail_info && content.info.thumbnail_info.mimetype)
        || (content.info && content.info.mimetype) || 'application/octet-stream';
      let blob = new Blob([data], { type });
      if (!raw && isHeic(content) && /^image\//.test(type)) blob = await viewable(blob);
      const u = URL.createObjectURL(blob);
      if (blob.type === 'image/jpeg' && !/^image\/jpe?g$/i.test(type)) converted.add(u);
      return u;
    })().catch((e) => { cache.delete(key); throw e; }));
  }
  return cache.get(key);
}

// An iPhone (HEIC) photo (5 Dec): most browsers (all but Safari) cannot show one, so the dashboard makes a JPEG
// of it (gateway/heic_preview.py) to show and to send. Its original bytes are given there only for that.
const HEIC = /\.(heic|heif)$/i;
const HEIC_TYPE = /^image\/hei[cf]/i;
const converted = new Set();                   // object URLs of a JPEG made from a HEIC photo
export const isHeic = (content) => HEIC_TYPE.test((content.info && content.info.mimetype) || (content.file && content.file.mimetype) || '')
  || HEIC.test(content.body || '');
const decodes = (blob) => createImageBitmap(blob).then((b) => { b.close?.(); return true; }, () => false);
export async function serverJpeg(blob) {
  try {
    const r = await api('/api/v2/media/heic-jpeg', { method: 'POST', raw: blob, headers: { 'Content-Type': 'application/octet-stream' } });
    if (!r.ok) return null;
    const j = await r.blob();
    return j.size ? new Blob([j], { type: 'image/jpeg' }) : null;
  } catch (e) { return null; }
}
async function viewable(blob) {
  if (await decodes(blob)) return blob;        // Safari
  const j = await serverJpeg(blob);
  if (!j) throw new Error('a HEIC photo this browser cannot show');
  return j;
}

const size = (n) => (!n ? '' : n < 1024 ? `${n} B` : n < 1048576 ? `${Math.round(n / 1024)} KB` : `${(n / 1048576).toFixed(1)} MB`);
const clock = (s) => (Number.isFinite(s) ? `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}` : '–:––');

// A voice note: ▶, its length, and a bar to drag. The sound is fetched on the first ▶.
export function voiceNote(c, content) {
  const dur = content.info && content.info.duration ? content.info.duration / 1000 : NaN;
  const audio = new Audio();
  const btn = h('button', { type: 'button', class: 'mx-play', 'aria-label': 'Play the voice note' }, '▶');
  const bar = h('input', { type: 'range', class: 'mx-seek', min: '0', max: '1000', value: '0', 'aria-label': 'Position' });
  const time = h('span', { class: 'when mx-dur' }, clock(dur));
  const note = h('span', { class: 'when mx-media-err' });
  let ready = null;
  const load = () => (ready = ready || mediaUrl(c, content).then((u) => { audio.src = u; }));
  btn.addEventListener('click', async (e) => {
    e.stopPropagation();
    if (!audio.paused) { audio.pause(); return; }
    btn.disabled = true;
    try { await load(); await audio.play(); } catch (err) { note.textContent = 'This voice note could not be played.'; }
    btn.disabled = false;
  });
  audio.addEventListener('play', () => { btn.textContent = '❚❚'; btn.setAttribute('aria-label', 'Pause'); });
  audio.addEventListener('pause', () => { btn.textContent = '▶'; btn.setAttribute('aria-label', 'Play the voice note'); });
  audio.addEventListener('timeupdate', () => {
    const d = Number.isFinite(audio.duration) ? audio.duration : dur;
    if (d) bar.value = String(Math.round((audio.currentTime / d) * 1000));
    time.textContent = audio.paused && !audio.currentTime ? clock(d) : clock(audio.currentTime);
  });
  audio.addEventListener('ended', () => { bar.value = '0'; time.textContent = clock(audio.duration || dur); });
  bar.addEventListener('input', async () => {
    await load().catch(() => {});
    const d = Number.isFinite(audio.duration) ? audio.duration : dur;
    if (d) audio.currentTime = (Number(bar.value) / 1000) * d;
  });
  for (const ev of ['pointerdown', 'click']) bar.addEventListener(ev, (e) => e.stopPropagation());
  return h('div', { class: 'mx-voice' }, btn, bar, time, note);
}

// An image: a thumbnail in the bubble; a tap opens it full screen.
export function imageThumb(c, content) {
  const img = h('img', { class: 'mx-img', alt: content.body || 'An image' });
  const w = content.info && content.info.w, hgt = content.info && content.info.h;
  if (w && hgt) img.style.aspectRatio = `${w} / ${hgt}`;
  const box = h('button', { type: 'button', class: 'mx-img-box', 'aria-label': `Open the image${content.body ? `: ${content.body}` : ''}` }, img);
  mediaUrl(c, content, true).then((u) => { img.src = u; }).catch(() => mediaUrl(c, content).then((u) => { img.src = u; }))
    .catch(() => { if (isHeic(content)) box.replaceWith(heicTile(c, content)); else box.replaceChildren(h('em', { class: 'when' }, 'This image could not be opened.')); });
  box.addEventListener('click', (e) => { e.stopPropagation(); viewer(c, content); });
  return box;
}

// An iPhone photo no JPEG could be made of: a tile that says so, and a tap saves the photo as it was sent.
function heicTile(c, content) {
  const card = fileCard(c, { ...content, info: { ...(content.info || {}), mimetype: 'image/heic' } }, 'm.file', { raw: true });
  card.classList.add('mx-heic');
  card.querySelector('.mx-file-ico').replaceChildren('📷');
  card.querySelector('.when').textContent = 'Photo (HEIC) · tap to save';
  return card;
}

// Full screen: the image fitted to the screen; pinch or double-tap to zoom, Save, and ✕ (or a tap on the
// dark edge, Escape, or a swipe down) to close.
function viewer(c, content) {
  const img = h('img', { class: 'mx-view-img', alt: content.body || 'An image' });
  const save = h('a', { class: 'btn quiet small', download: content.body || 'image' }, 'Save');
  const layer = h('div', { class: 'mx-view', role: 'dialog', 'aria-modal': 'true', 'aria-label': content.body || 'Image' },
    h('div', { class: 'mx-view-bar' }, h('span', { class: 'mx-view-name' }, content.body || ''), save,
      h('button', { type: 'button', class: 'btn quiet small', 'aria-label': 'Close', onclick: () => close() }, '✕')),
    h('div', { class: 'mx-view-stage' }, img));
  const key = (e) => { if (e.key === 'Escape') close(); };
  function close() { layer.remove(); document.removeEventListener('keydown', key); }
  document.addEventListener('keydown', key);
  layer.querySelector('.mx-view-stage').addEventListener('click', (e) => { if (e.target === e.currentTarget) close(); });
  let y0 = null;
  img.addEventListener('touchstart', (e) => { y0 = e.touches.length === 1 && img.classList.contains('zoomed') === false ? e.touches[0].clientY : null; }, { passive: true });
  img.addEventListener('touchend', (e) => { if (y0 !== null && e.changedTouches[0].clientY - y0 > 120) close(); y0 = null; });
  img.addEventListener('dblclick', () => img.classList.toggle('zoomed'));
  mediaUrl(c, content).then((u) => { img.src = u; save.href = u; if (converted.has(u)) save.download = (content.body || 'photo').replace(HEIC, '') + '.jpg'; }).catch(() => { img.replaceWith(h('p', { class: 'when' }, 'This image could not be opened.')); });
  document.body.append(layer);
}

// A file or a video: its name and size; a tap opens it (a video plays in the bubble).
export function fileCard(c, content, kind, { raw = false } = {}) {
  const name = content.body || 'A file';
  const card = h('button', { type: 'button', class: 'mx-file' },
    h('span', { class: 'mx-file-ico', 'aria-hidden': 'true' }, kind === 'm.video' ? '▶' : icon(ICONS.file)),
    h('span', { class: 'mx-file-text' }, h('strong', {}, name), h('span', { class: 'when' }, size(content.info && content.info.size))));
  card.addEventListener('click', async (e) => {
    e.stopPropagation();
    card.disabled = true;
    try {
      const u = await mediaUrl(c, content, false, { raw });
      if (kind === 'm.video') card.replaceWith(h('video', { class: 'mx-video', src: u, controls: '', autoplay: '', playsinline: '' }));
      else { const a = h('a', { href: u, download: name, target: '_blank', rel: 'noopener' }); document.body.append(a); a.click(); a.remove(); }
    } catch (err) { card.querySelector('.when').textContent = 'This file could not be opened.'; }
    card.disabled = false;
  });
  return card;
}

// Sending a photo or a file (📎): encrypted first when the room is, then uploaded and sent as an
// m.image / m.video / m.audio / m.file message. ``extra`` adds fields (a group's mentions).
// In two steps for several at once (23 Nov): every file is uploaded first (prepareFile), then the
// messages go out back to back (sendPrepared), so the agent's merge sees them together with the text.
export async function sendFile(c, roomId, file, opts = {}) {
  return sendPrepared(c, roomId, await prepareFile(c, roomId, file), opts);
}
export function sendPrepared(c, roomId, content, { threadId = null, extra = {} } = {}) {
  const msg = { ...content, ...extra };
  return threadId ? c.sendMessage(roomId, threadId, msg) : c.sendMessage(roomId, msg);
}
// An iPhone (HEIC) photo: most browsers cannot show one, so it is sent as a JPEG: made here where this browser
// can read it (Safari), else by the dashboard (5 Dec); if neither can, it goes as it is, as a photo (the agent
// turns it into a picture it can see, and the bubble shows a "Photo (HEIC)" tile).
export async function asJpeg(file) {
  if (!(/^image\/hei[cf]/i.test(file.type) || HEIC.test(file.name || ''))) return file;
  try {
    const bmp = await createImageBitmap(file);
    const canvas = document.createElement('canvas');
    canvas.width = bmp.width; canvas.height = bmp.height;
    canvas.getContext('2d').drawImage(bmp, 0, 0);
    bmp.close?.();
    const blob = await new Promise((ok) => canvas.toBlob(ok, 'image/jpeg', 0.9));
    if (blob) return new File([blob], (file.name || 'photo').replace(HEIC, '') + '.jpg', { type: 'image/jpeg' });
  } catch (e) { /* this browser cannot read HEIC */ }
  const j = await serverJpeg(file);
  if (j) return new File([j], (file.name || 'photo').replace(HEIC, '') + '.jpg', { type: 'image/jpeg' });
  return file.type ? file : new File([file], file.name, { type: 'image/heic' });
}
export async function prepareFile(c, roomId, file) {
  file = await asJpeg(file);
  const data = await file.arrayBuffer();
  const room = c.getRoom(roomId);
  const encrypted = !!(room && (room.hasEncryptionStateEvent ? room.hasEncryptionStateEvent() : c.isRoomEncrypted?.(roomId)));
  const type = file.type || 'application/octet-stream';
  const msgtype = type.startsWith('image/') ? 'm.image' : type.startsWith('video/') ? 'm.video' : type.startsWith('audio/') ? 'm.audio' : 'm.file';
  const info = { mimetype: type, size: file.size };
  if (msgtype === 'm.image') {
    try { const bmp = await createImageBitmap(file); info.w = bmp.width; info.h = bmp.height; bmp.close?.(); } catch (e) { /* size unknown */ }
  }
  let content;
  if (encrypted) {
    const enc = await encryptAttachment(data);
    const up = await c.uploadContent(new Blob([enc.data], { type: 'application/octet-stream' }), { type: 'application/octet-stream', includeFilename: false });
    content = { msgtype, body: file.name, info, file: { ...enc.file, url: up.content_uri, mimetype: type } };
  } else {
    const up = await c.uploadContent(file, { type, name: file.name });
    content = { msgtype, body: file.name, info, url: up.content_uri };
  }
  return content;
}

export { size as fileSize, icon, ICONS };
