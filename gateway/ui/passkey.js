// Passkeys in the browser (5 Dec): sign in to Logos with this device's fingerprint or face (WebAuthn). The server
// half is gateway/auth/passkeys.py; this is the small part a page needs: whether the device can do it, and the two
// calls, with the bytes turned to and from the text the server sends. Used by the login page (gateway/html/login.html,
// which loads it by its address: no build step, no other module of the app) and by Settings › Sign-in (signin.js).
// It imports nothing, so the login page can load it before anyone is signed in.

const toBytes = (s) => {
  const b = atob(String(s).replace(/-/g, '+').replace(/_/g, '/').padEnd(Math.ceil(String(s).length / 4) * 4, '='));
  return Uint8Array.from(b, (c) => c.charCodeAt(0)).buffer;
};
const toText = (buf) => {
  let s = '';
  for (const b of new Uint8Array(buf)) s += String.fromCharCode(b);
  return btoa(s).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
};

// This device has a fingerprint, face or screen-lock check a page may use. False on anything else, and on a page
// that is not served securely (the browser then has no navigator.credentials).
export async function supported() {
  try {
    return !!(window.PublicKeyCredential && navigator.credentials && navigator.credentials.create
      && await window.PublicKeyCredential.isUserVerifyingPlatformAuthenticatorAvailable());
  } catch (e) { return false; }
}

const descriptors = (list) => (list || []).map((c) => ({ ...c, id: toBytes(c.id) }));

// What the device made or signed, as the server reads it.
function asJSON(cred) {
  const r = cred.response;
  const response = { clientDataJSON: toText(r.clientDataJSON) };
  if (r.attestationObject) {
    response.attestationObject = toText(r.attestationObject);
    response.transports = typeof r.getTransports === 'function' ? r.getTransports() : [];
  } else {
    response.authenticatorData = toText(r.authenticatorData);
    response.signature = toText(r.signature);
    if (r.userHandle && r.userHandle.byteLength) response.userHandle = toText(r.userHandle);
  }
  return { id: cred.id, rawId: toText(cred.rawId), type: cred.type, response,
    authenticatorAttachment: cred.authenticatorAttachment || undefined,
    clientExtensionResults: typeof cred.getClientExtensionResults === 'function' ? cred.getClientExtensionResults() : {} };
}

// Make a passkey on this device from the server's options (POST /auth/passkeys/register/begin → publicKey).
export async function create(publicKey) {
  const cred = await navigator.credentials.create({ publicKey: { ...publicKey, challenge: toBytes(publicKey.challenge),
    user: { ...publicKey.user, id: toBytes(publicKey.user.id) }, excludeCredentials: descriptors(publicKey.excludeCredentials) } });
  return asJSON(cred);
}

// Sign the server's challenge with a passkey this device holds (POST /auth/passkeys/login/begin → publicKey).
export async function get(publicKey) {
  const cred = await navigator.credentials.get({ publicKey: { ...publicKey, challenge: toBytes(publicKey.challenge),
    allowCredentials: descriptors(publicKey.allowCredentials) } });
  return asJSON(cred);
}

// Why the device's own prompt ended without a passkey, as one of: 'cancelled' (closed, timed out, or there is none
// here: a browser does not say which), 'already' (this device already has one for this account), 'unsupported'.
export function why(err) {
  const name = err && err.name;
  if (name === 'InvalidStateError') return 'already';
  if (name === 'NotSupportedError' || name === 'SecurityError') return 'unsupported';
  return 'cancelled';
}

// This device's own note of the passkey it added (its id at the server), so Settings can mark "This device" and the
// offer after a password sign-in is not made twice. Nothing secret; another device never sees it.
const HERE = 'logos.passkey.here', DECLINED = 'logos.passkey.offer';
const mem = (k, v) => { try { if (v === undefined) return localStorage.getItem(k); if (v === null) localStorage.removeItem(k); else localStorage.setItem(k, v); } catch (e) { /* no storage */ } return null; };
export const here = () => mem(HERE) || '';
export const setHere = (id) => mem(HERE, id || null);
export const declined = () => mem(DECLINED) === 'no';
export const decline = () => mem(DECLINED, 'no');
// The sign-in page asks for the fingerprint by itself on a device that has a passkey (one touch, nothing to find).
// Not straight after the person chose to sign out, or "Use password instead" at the app lock: those leave this note
// of when, and the sign-in page does not ask for the next half minute (however many times it is loaded meanwhile).
const NO_AUTO = 'logos.passkey.noauto', NO_AUTO_MS = 30000;
export const skipAuto = () => mem(NO_AUTO, String(Date.now()));
export const skippingAuto = () => {
  const at = Number(mem(NO_AUTO) || 0);
  if (at && Date.now() - at < NO_AUTO_MS && Date.now() >= at) return true;
  if (at) mem(NO_AUTO, null);
  return false;
};
