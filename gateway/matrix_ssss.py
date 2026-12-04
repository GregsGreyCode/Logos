"""An agent's Matrix secret storage and cross-signing identity, worked on from the host (docs/secrets.md).

Behind ``scripts/logos-rotate <agent> recovery`` and ``<agent> reset-identity``. The formats are the Matrix spec's
(``m.secret_storage.v1.aes-hmac-sha2``, base58 recovery keys, ed25519 cross-signing keys), the same as mautrix (the
agents' library) and matrix-js-sdk (the Logos chat) write and read.

* :func:`rekey` gives the agent a new recovery key and nothing else: its secret storage gets a new key, the
  cross-signing private keys and the message-backup key are stored again under it, and the old key then opens
  nothing. The identity (the master key people's devices know) stays, so nobody has to verify the agent again.
* :func:`reset_identity` makes the agent a new identity: new cross-signing keys, its device signed with them, and a
  new recovery key over them. Every device that knew the agent sees the change; Logos records it
  (gateway/agent_identity.py) so its own chat accepts the change quietly.

Nothing here prints or logs a secret: errors name the step and the server's error code only.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import urllib.parse
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives import serialization

ALGORITHM = "m.secret_storage.v1.aes-hmac-sha2"
DEFAULT_KEY = "m.secret_storage.default_key"
MASTER, SELF_SIGNING, USER_SIGNING = "m.cross_signing.master", "m.cross_signing.self_signing", "m.cross_signing.user_signing"
BACKUP = "m.megolm_backup.v1"
#: The secrets Logos looks after (all a Logos agent or the Logos chat ever stores).
SECRETS = (MASTER, SELF_SIGNING, USER_SIGNING, BACKUP)
CROSS_SIGNING = (MASTER, SELF_SIGNING, USER_SIGNING)


class SSSSError(Exception):
    pass


# ── encodings ─────────────────────────────────────────────────────────────────────────────────

def b64(data: bytes) -> str:
    """Unpadded standard base64, as Matrix writes it."""
    return base64.b64encode(data).decode("ascii").rstrip("=")


def unb64(text: str) -> bytes:
    text = str(text or "")
    return base64.b64decode(text + "=" * (-len(text) % 4))


_B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


def b58encode(data: bytes) -> str:
    n = int.from_bytes(data, "big")
    out = ""
    while n:
        n, r = divmod(n, 58)
        out = _B58[r] + out
    return "1" * (len(data) - len(data.lstrip(b"\0"))) + out


def b58decode(text: str) -> bytes:
    n = 0
    for ch in text:
        i = _B58.find(ch)
        if i < 0:
            raise ValueError("not base58")
        n = n * 58 + i
    body = n.to_bytes((n.bit_length() + 7) // 8, "big") if n else b""
    return b"\0" * (len(text) - len(text.lstrip("1"))) + body


def encode_recovery_key(raw: bytes) -> str:
    """The spec's recovery key: 0x8B 0x01, the 32-byte key, a parity byte; base58, in groups of four."""
    data = bytes([0x8B, 0x01]) + raw
    parity = 0
    for b in data:
        parity ^= b
    text = b58encode(data + bytes([parity]))
    return " ".join(text[i:i + 4] for i in range(0, len(text), 4))


def decode_recovery_key(text: str) -> Optional[bytes]:
    try:
        data = b58decode("".join(str(text or "").split()))
    except ValueError:
        return None
    if len(data) != 35 or data[0] != 0x8B or data[1] != 0x01:
        return None
    parity = 0
    for b in data[:34]:
        parity ^= b
    return data[2:34] if parity == data[34] else None


def canonical(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


# ── aes-hmac-sha2 ─────────────────────────────────────────────────────────────────────────────

def _derive(key: bytes, name: str) -> Tuple[bytes, bytes]:
    out = HKDF(algorithm=hashes.SHA256(), length=64, salt=b"\0" * 32, info=name.encode("utf-8")).derive(key)
    return out[:32], out[32:]


def _ctr(key: bytes, iv: bytes, data: bytes) -> bytes:
    enc = Cipher(algorithms.AES(key), modes.CTR(iv)).encryptor()
    return enc.update(data) + enc.finalize()


def _iv() -> bytes:
    iv = bytearray(os.urandom(16))
    iv[8] &= 0x7F                       # the spec's advice, so the counter never wraps
    return bytes(iv)


def key_mac(raw: bytes, iv_b64: str) -> str:
    """The check value a key description carries: 32 zero bytes encrypted under the empty name."""
    aes, mac = _derive(raw, "")
    return b64(hmac.digest(mac, _ctr(aes, unb64(iv_b64), b"\0" * 32), hashlib.sha256))


def key_fits(meta: Mapping[str, Any], raw: bytes) -> bool:
    if not isinstance(meta, Mapping) or meta.get("algorithm") != ALGORITHM or not meta.get("iv") or not meta.get("mac"):
        return False
    return hmac.compare_digest(str(meta["mac"]).rstrip("="), key_mac(raw, meta["iv"]))


def new_key() -> Tuple[str, bytes, Dict[str, str]]:
    """``(key id, raw key, its description)`` for a new secret storage key."""
    raw = os.urandom(32)
    iv = b64(_iv())
    return b64(os.urandom(24)).replace("/", "_").replace("+", "-"), raw, \
        {"algorithm": ALGORITHM, "iv": iv, "mac": key_mac(raw, iv)}


def encrypt(raw: bytes, name: str, plaintext: str) -> Dict[str, str]:
    aes, mac = _derive(raw, name)
    iv = _iv()
    ct = _ctr(aes, iv, plaintext.encode("utf-8"))
    return {"iv": b64(iv), "ciphertext": b64(ct), "mac": b64(hmac.digest(mac, ct, hashlib.sha256))}


def decrypt(raw: bytes, name: str, data: Mapping[str, Any]) -> str:
    aes, mac = _derive(raw, name)
    ct = unb64(data.get("ciphertext", ""))
    if not hmac.compare_digest(unb64(data.get("mac", "")), hmac.digest(mac, ct, hashlib.sha256)):
        raise SSSSError(f"{name}: the key does not open it")
    return _ctr(aes, unb64(data.get("iv", "")), ct).decode("utf-8")


# ── ed25519 cross-signing ─────────────────────────────────────────────────────────────────────

def public_of(seed: bytes) -> str:
    pub = Ed25519PrivateKey.from_private_bytes(seed).public_key()
    return b64(pub.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw))


def sign_json(obj: Mapping[str, Any], seed: bytes, user_id: str) -> Dict[str, Any]:
    """``obj`` with a signature by ``seed`` added (signatures/unsigned left out of what is signed)."""
    body = {k: v for k, v in obj.items() if k not in ("signatures", "unsigned")}
    sig = b64(Ed25519PrivateKey.from_private_bytes(seed).sign(canonical(body)))
    out = dict(obj)
    sigs = {u: dict(s) for u, s in (obj.get("signatures") or {}).items()}
    sigs.setdefault(user_id, {})[f"ed25519:{public_of(seed)}"] = sig
    out["signatures"] = sigs
    return out


def verify_json(obj: Mapping[str, Any], public_b64: str, user_id: str) -> bool:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    from cryptography.exceptions import InvalidSignature
    sig = ((obj.get("signatures") or {}).get(user_id) or {}).get(f"ed25519:{public_b64}")
    if not sig:
        return False
    body = {k: v for k, v in obj.items() if k not in ("signatures", "unsigned")}
    try:
        Ed25519PublicKey.from_public_bytes(unb64(public_b64)).verify(unb64(sig), canonical(body))
        return True
    except (InvalidSignature, ValueError):
        return False


def cross_signing_keys(user_id: str, seeds: Mapping[str, bytes]) -> Dict[str, Dict[str, Any]]:
    """The three public key objects for /keys/device_signing/upload, the self- and user-signing ones signed by
    the master key (``seeds``: {MASTER, SELF_SIGNING, USER_SIGNING: 32-byte seed})."""
    def key(usage: str, seed: bytes) -> Dict[str, Any]:
        pub = public_of(seed)
        return {"user_id": user_id, "usage": [usage], "keys": {f"ed25519:{pub}": pub}}
    return {
        "master_key": key("master", seeds[MASTER]),
        "self_signing_key": sign_json(key("self_signing", seeds[SELF_SIGNING]), seeds[MASTER], user_id),
        "user_signing_key": sign_json(key("user_signing", seeds[USER_SIGNING]), seeds[MASTER], user_id),
    }


# ── the agent's account on the server ─────────────────────────────────────────────────────────

class Account:
    """One Matrix login. ``call(method, path, body)`` returns the server's JSON (errors included, as
    :meth:`gateway.matrix_host.MatrixHost._call` does); it carries the access token itself."""

    def __init__(self, user_id: str, call: Callable[[str, str, Optional[dict]], dict]):
        self.user_id = user_id
        self.call = call

    def _ad_path(self, kind: str) -> str:
        return (f"/_matrix/client/v3/user/{urllib.parse.quote(self.user_id, safe='')}/account_data/"
                f"{urllib.parse.quote(kind, safe='')}")

    def account_data(self, kind: str) -> Optional[dict]:
        got = self.call("GET", self._ad_path(kind), None)
        if got.get("errcode") == "M_NOT_FOUND":
            return None
        if got.get("errcode"):
            raise SSSSError(f"reading {kind}: {got.get('errcode')}")
        return got

    def set_account_data(self, kind: str, content: Mapping[str, Any]) -> None:
        got = self.call("PUT", self._ad_path(kind), dict(content))
        if got.get("errcode"):
            raise SSSSError(f"writing {kind}: {got.get('errcode')}")

    def whoami(self) -> str:
        got = self.call("GET", "/_matrix/client/v3/account/whoami", None)
        if got.get("errcode"):
            raise SSSSError(f"the agent's Matrix login does not work ({got.get('errcode')})")
        return str(got.get("user_id") or "")

    def master_key(self) -> str:
        """The master public key the server has for this account ("" when none)."""
        got = self.call("POST", "/_matrix/client/v3/keys/query", {"device_keys": {self.user_id: []}})
        mk = (got.get("master_keys") or {}).get(self.user_id) or {}
        keys = list((mk.get("keys") or {}).values())
        return str(keys[0]) if keys else ""

    def device_keys(self, device_id: str) -> Optional[dict]:
        got = self.call("POST", "/_matrix/client/v3/keys/query", {"device_keys": {self.user_id: [device_id]}})
        return ((got.get("device_keys") or {}).get(self.user_id) or {}).get(device_id)

    def upload_cross_signing(self, keys: Mapping[str, Any], password: str) -> None:
        path = "/_matrix/client/v3/keys/device_signing/upload"
        got = self.call("POST", path, dict(keys))
        if got.get("session") or got.get("flows"):
            auth = {"type": "m.login.password", "identifier": {"type": "m.id.user", "user": self.user_id},
                    "password": password}
            if got.get("session"):
                auth["session"] = got["session"]
            got = self.call("POST", path, {**keys, "auth": auth})
        if got.get("errcode"):
            raise SSSSError(f"uploading the new cross-signing keys: {got.get('errcode')}")

    def upload_signatures(self, signed: Mapping[str, Any]) -> None:
        got = self.call("POST", "/_matrix/client/v3/keys/signatures/upload", dict(signed))
        if got.get("errcode") or got.get("failures"):
            raise SSSSError(f"uploading the device's signature: {got.get('errcode') or 'refused'}")


# ── what is stored ────────────────────────────────────────────────────────────────────────────

def open_storage(acct: Account, recovery_key: str) -> Tuple[str, bytes, Dict[str, str]]:
    """``(key id, raw key, {secret: plaintext})`` of the agent's secret storage, opened with ``recovery_key``."""
    raw = decode_recovery_key(recovery_key)
    if raw is None:
        raise SSSSError("the agent's current recovery key is not a recovery key (the file in its home volume)")
    default = acct.account_data(DEFAULT_KEY) or {}
    key_id = str(default.get("key") or "")
    if not key_id:
        raise SSSSError("the agent has no secret storage yet (start it once with Matrix on)")
    meta = acct.account_data(f"m.secret_storage.key.{key_id}") or {}
    if not key_fits(meta, raw):
        raise SSSSError("the agent's current recovery key does not fit its secret storage "
                        "(see docs/secrets.md: then only reset-identity helps)")
    plain: Dict[str, str] = {}
    for name in SECRETS:
        stored = acct.account_data(name) or {}
        enc = (stored.get("encrypted") or {}).get(key_id)
        if enc:
            plain[name] = decrypt(raw, name, enc)
    missing = [n for n in CROSS_SIGNING if n not in plain]
    if missing:
        raise SSSSError(f"the agent's secret storage does not hold {', '.join(missing)}")
    return key_id, raw, plain


def check_seeds_match(acct: Account, plain: Mapping[str, str]) -> None:
    """The master key stored is the one the server knows (else re-storing it would keep a stale identity)."""
    server = acct.master_key()
    stored = public_of(unb64(plain[MASTER]))
    if server and server != stored:
        raise SSSSError("the master key in the agent's secret storage is not the one the server has; "
                        "reset-identity is the way out")


def _store_under(acct: Account, plain: Mapping[str, str], keys: List[Tuple[str, bytes]]) -> None:
    for name, value in plain.items():
        acct.set_account_data(name, {"encrypted": {kid: encrypt(raw, name, value) for kid, raw in keys}})


def _replace_storage(acct: Account, plain: Mapping[str, str], old: Optional[Tuple[str, bytes]],
                     pending: Callable[[str], None], commit: Callable[[str], None],
                     say: Callable[[str], None], old_meanwhile: bool = True) -> str:
    """Put ``plain`` under a new key, step by step so a stop half-way never leaves the agent with no key that
    works: the new key is saved aside (``pending``) before the server knows it; the secrets are stored under both
    keys; the new one becomes the default and is checked; only then is it saved for good (``commit``) and the old
    key's copies taken away. ``old_meanwhile=False``: the secrets are never written under the old key (new private
    keys, after a leak), which then only loses its description."""
    key_id, raw, meta = new_key()
    recovery = encode_recovery_key(raw)
    pending(recovery)
    acct.set_account_data(f"m.secret_storage.key.{key_id}", meta)
    both = [old, (key_id, raw)] if old and old_meanwhile else [(key_id, raw)]
    _store_under(acct, plain, both)
    acct.set_account_data(DEFAULT_KEY, {"key": key_id})
    for name, value in plain.items():
        enc = ((acct.account_data(name) or {}).get("encrypted") or {}).get(key_id)
        if not enc or decrypt(raw, name, enc) != value:
            raise SSSSError(f"{name} did not read back with the new key; the old key still works")
    say("the new key opens everything; saving it in the agent's home volume")
    commit(recovery)
    if old:
        if old_meanwhile:
            _store_under(acct, plain, [(key_id, raw)])
        acct.set_account_data(f"m.secret_storage.key.{old[0]}", {})
    return recovery


def rekey(acct: Account, recovery_key: str, *, pending: Callable[[str], None], commit: Callable[[str], None],
          dry_run: bool = False, say: Callable[[str], None] = print) -> List[str]:
    """A new recovery key over the same identity. Returns the names of the secrets stored again."""
    old_id, old_raw, plain = open_storage(acct, recovery_key)
    check_seeds_match(acct, plain)
    names = sorted(plain)
    say(f"the current recovery key opens the agent's secret storage ({', '.join(names)})")
    if dry_run:
        return names
    _replace_storage(acct, plain, (old_id, old_raw), pending, commit, say)
    say("the old recovery key opens nothing any more")
    return names


def new_seeds() -> Dict[str, bytes]:
    return {name: os.urandom(32) for name in CROSS_SIGNING}


def reset_identity(acct: Account, password: str, device_id: str, recovery_key: str, *,
                   pending: Callable[[str], None], commit: Callable[[str], None],
                   record: Callable[[str], None], unrecord: Callable[[str], None],
                   dry_run: bool = False, say: Callable[[str], None] = print,
                   seeds: Optional[Dict[str, bytes]] = None) -> str:
    """A new identity for the agent. ``record(master key)`` is called before the server gets the new keys (so a
    Logos chat seeing them finds the record), ``unrecord`` if the server refuses them. Returns the new master key."""
    old: Optional[Tuple[str, bytes]] = None
    keep: Dict[str, str] = {}
    try:
        old_id, old_raw, plain = open_storage(acct, recovery_key) if recovery_key else ("", b"", {})
        if old_id:
            old = (old_id, old_raw)
            keep = {BACKUP: plain[BACKUP]} if BACKUP in plain else {}
    except SSSSError as e:
        say(f"the old secret storage could not be opened ({e}); starting a new one")
    if not acct.device_keys(device_id):
        raise SSSSError(f"the server does not know the agent's device {device_id}")
    if dry_run:
        say("would make new cross-signing keys, sign the agent's device with them and store them under a new "
            "recovery key" + (" (the message backup key kept)" if keep else ""))
        return ""
    seeds = seeds or new_seeds()
    keys = cross_signing_keys(acct.user_id, seeds)
    master = public_of(seeds[MASTER])
    record(master)
    try:
        acct.upload_cross_signing(keys, password)
    except SSSSError:
        unrecord(master)
        raise
    say("new cross-signing keys are on the server")
    device = acct.device_keys(device_id) or {}
    signed = sign_json(device, seeds[SELF_SIGNING], acct.user_id)
    acct.upload_signatures({acct.user_id: {device_id: signed}})
    say(f"the agent's device {device_id} is signed by its new identity")
    plain = {name: b64(seed) for name, seed in seeds.items()}
    plain.update(keep)
    _replace_storage(acct, plain, old, pending, commit, say, old_meanwhile=False)
    return master
