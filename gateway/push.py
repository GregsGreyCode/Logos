"""Phone notifications (F37): the dashboard is the Matrix push gateway for its own web app.

How it fits together (docs/push.md):

1. On a phone, Settings › Notifications turns them on for that device. The browser asks permission,
   subscribes to Web Push with this server's public key, and posts the subscription here
   (``POST /api/v2/push/subscribe``). Logos keeps it under a random ``pushkey``.
2. The browser then registers that pushkey with the person's Matrix account as an HTTP pusher whose
   gateway is this dashboard on the Docker bridge (``/_matrix/push/v1/notify``).
3. When a message should notify the person (Matrix's push rules: their DMs, group messages,
   mentions; never their own), the Matrix server posts here. Logos sends the phone an encrypted Web
   Push (RFC 8291, aes128gcm; VAPID, RFC 8292) saying who wrote. The content is end-to-end encrypted
   and is not read here. For an agent's reply, the agent itself hands Logos its first words as it
   sends it (gateway/alert_text.py), and the alert shows them; a person's message stays "New message".
   A push without an event (only the room's unread count, after it was read) sends nothing: the page
   clears a room's notification when the room is opened.

The VAPID key is made once and kept, owner-only, beside auth.db. A subscription the push service
says is gone (404/410) is kept, marked gone, for GONE_KEEP_S: its pushkey stays with Matrix, so the phone can renew
its subscription under it by itself, with no page open (sw.js, ``POST /api/v2/push/renew``). After that it is
forgotten and its pushkey returned to Matrix as rejected. Every alert that did not get through is noted in push.db for
HISTORY_KEEP_S (``python -m gateway.push <folder>`` lists them).
"""
from __future__ import annotations

import asyncio
import base64
import ipaddress
import json
import logging
import os
import re
import secrets
import sqlite3
import time
from pathlib import Path
from typing import Any, Dict, Iterable, Mapping, Optional, Tuple
from urllib.parse import quote, unquote, urlsplit

import aiohttp
import jwt
from aiohttp import web
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

logger = logging.getLogger(__name__)

APP_ID = "logos.web"
NOTIFY_PATH = "/_matrix/push/v1/notify"
VAPID_SUBJECT = "mailto:push@logos.invalid"      # no person's address leaves this machine
TTL = 12 * 3600                                  # a phone off for longer misses the push, not the message
RECORD_SIZE = 4096
GONE_KEEP_S = 30 * 86400                         # how long a phone that is gone may still renew itself
HISTORY_KEEP_S = 90 * 86400                      # what did not get through, and phones gone and renewed
# The Matrix server reaches the dashboard from the Docker bridge; nothing else may post pushes.
TRUSTED = [ipaddress.ip_network(n) for n in ("127.0.0.0/8", "::1/128", "172.16.0.0/12")]
TIMEOUT = aiohttp.ClientTimeout(total=15)


def b64u(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def unb64u(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


# ── where things are kept ────────────────────────────────────────────────────────────────────

class Store:
    """Subscriptions (pushkey -> person, endpoint, keys) and the VAPID key, in ``folder``."""

    def __init__(self, folder: Path):
        self.folder = Path(folder)
        self.db = self.folder / "push.db"
        self.key_file = self.folder / "push-vapid.pem"
        self.folder.mkdir(parents=True, exist_ok=True)
        with self._conn() as c:
            c.execute("CREATE TABLE IF NOT EXISTS subs (pushkey TEXT PRIMARY KEY, username TEXT NOT NULL, "
                      "endpoint TEXT NOT NULL, p256dh TEXT NOT NULL, auth TEXT NOT NULL, device TEXT, created INTEGER)")
            if "gone" not in [r[1] for r in c.execute("PRAGMA table_info(subs)")]:
                c.execute("ALTER TABLE subs ADD COLUMN gone INTEGER")
            c.execute("CREATE TABLE IF NOT EXISTS history (at INTEGER NOT NULL, username TEXT, device TEXT, "
                      "what TEXT NOT NULL, status INTEGER, why TEXT)")

    def _conn(self) -> sqlite3.Connection:
        return sqlite3.connect(self.db)

    def vapid_key(self) -> ec.EllipticCurvePrivateKey:
        if self.key_file.exists():
            return serialization.load_pem_private_key(self.key_file.read_bytes(), password=None)
        key = ec.generate_private_key(ec.SECP256R1())
        pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
        fd = os.open(self.key_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(pem)
        return key

    def public_key(self) -> str:
        return b64u(raw_public(self.vapid_key().public_key()))

    def add(self, username: str, endpoint: str, p256dh: str, auth: str, device: str = "") -> str:
        pushkey = secrets.token_urlsafe(24)
        with self._conn() as c:
            c.execute("DELETE FROM subs WHERE endpoint = ?", (endpoint,))      # the same phone subscribing again
            c.execute("INSERT INTO subs (pushkey, username, endpoint, p256dh, auth, device, created) VALUES (?, ?, ?, ?, ?, ?, ?)",
                      (pushkey, username, endpoint, p256dh, auth, device[:80], int(time.time())))
        return pushkey

    def renew(self, pushkey: str, username: str, endpoint: str, p256dh: str, auth: str) -> bool:
        """The same phone under a new subscription: its pushkey, and so its Matrix pusher, stays."""
        with self._conn() as c:
            cur = c.execute("UPDATE subs SET endpoint = ?, p256dh = ?, auth = ?, gone = NULL WHERE pushkey = ? AND username = ?",
                            (endpoint, p256dh, auth, pushkey, username))
            if cur.rowcount:
                c.execute("DELETE FROM subs WHERE endpoint = ? AND pushkey != ?", (endpoint, pushkey))
        return cur.rowcount > 0

    def mark_gone(self, pushkey: str, endpoint: str) -> bool:
        """The push service no longer knows ``endpoint``. Only while the phone still has that one: an answer to an
        alert sent before the phone renewed itself says nothing of the new one. False when it was marked already."""
        with self._conn() as c:
            cur = c.execute("UPDATE subs SET gone = ? WHERE pushkey = ? AND endpoint = ? AND gone IS NULL",
                            (int(time.time()), pushkey, endpoint))
        return cur.rowcount > 0

    def gone(self, username: str) -> list:
        with self._conn() as c:
            rows = c.execute("SELECT pushkey, device, endpoint, gone FROM subs WHERE username = ? AND gone IS NOT NULL", (username,)).fetchall()
        return [{"pushkey": p, "device": d, "endpoint": e, "gone": t} for p, d, e, t in rows]

    def note(self, sub: Mapping[str, Any], what: str, status: Optional[int] = None, why: str = "") -> None:
        """Keep what became of an alert or a phone. Never what an alert said. Never raises: an alert matters more."""
        try:
            now = int(time.time())
            with self._conn() as c:
                c.execute("DELETE FROM history WHERE at < ?", (now - HISTORY_KEEP_S,))
                c.execute("INSERT INTO history VALUES (?, ?, ?, ?, ?, ?)",
                          (now, sub.get("username"), sub.get("device"), what, status, why[:200]))
        except sqlite3.Error:
            logger.warning("push: could not keep the history", exc_info=True)

    def history(self, most: int = 200) -> list:
        with self._conn() as c:
            rows = c.execute("SELECT at, username, device, what, status, why FROM history ORDER BY at DESC, rowid DESC LIMIT ?", (most,)).fetchall()
        return [dict(zip(("at", "username", "device", "what", "status", "why"), r)) for r in rows]

    def get(self, pushkey: str) -> Optional[Dict[str, Any]]:
        with self._conn() as c:
            row = c.execute("SELECT pushkey, username, endpoint, p256dh, auth, device, gone FROM subs WHERE pushkey = ?",
                            (pushkey,)).fetchone()
        return dict(zip(("pushkey", "username", "endpoint", "p256dh", "auth", "device", "gone"), row)) if row else None

    def remove(self, pushkey: str, username: Optional[str] = None) -> bool:
        with self._conn() as c:
            if username is None:
                cur = c.execute("DELETE FROM subs WHERE pushkey = ?", (pushkey,))
            else:
                cur = c.execute("DELETE FROM subs WHERE pushkey = ? AND username = ?", (pushkey, username))
        return cur.rowcount > 0

    def usernames(self) -> list:
        """Everyone with phone alerts on at least one device."""
        with self._conn() as c:
            return [r[0] for r in c.execute("SELECT DISTINCT username FROM subs WHERE gone IS NULL ORDER BY username").fetchall()]

    def devices(self, username: str) -> list:
        with self._conn() as c:
            rows = c.execute("SELECT pushkey, device, created FROM subs WHERE username = ? AND gone IS NULL ORDER BY created", (username,)).fetchall()
        return [{"pushkey": p, "device": d, "created": t} for p, d, t in rows]


def raw_public(key: ec.EllipticCurvePublicKey) -> bytes:
    return key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


# ── Web Push ─────────────────────────────────────────────────────────────────────────────────

def _hkdf(salt: bytes, ikm: bytes, info: bytes, length: int) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=length, salt=salt, info=info).derive(ikm)


def encrypt(payload: bytes, p256dh: str, auth: str, salt: Optional[bytes] = None,
            server_key: Optional[ec.EllipticCurvePrivateKey] = None) -> bytes:
    """RFC 8291 message encryption, one aes128gcm record (RFC 8188)."""
    ua_public = unb64u(p256dh)
    server_key = server_key or ec.generate_private_key(ec.SECP256R1())
    as_public = raw_public(server_key.public_key())
    shared = server_key.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua_public))
    ikm = _hkdf(unb64u(auth), shared, b"WebPush: info\x00" + ua_public + as_public, 32)
    salt = salt or os.urandom(16)
    cek = _hkdf(salt, ikm, b"Content-Encoding: aes128gcm\x00", 16)
    nonce = _hkdf(salt, ikm, b"Content-Encoding: nonce\x00", 12)
    if len(payload) > RECORD_SIZE - 17:
        raise ValueError("push payload too long")
    body = AESGCM(cek).encrypt(nonce, payload + b"\x02", None)
    return salt + RECORD_SIZE.to_bytes(4, "big") + bytes([len(as_public)]) + as_public + body


def vapid_headers(endpoint: str, key: ec.EllipticCurvePrivateKey, now: Optional[float] = None) -> Dict[str, str]:
    parts = urlsplit(endpoint)
    claims = {"aud": f"{parts.scheme}://{parts.netloc}", "exp": int((now or time.time()) + 12 * 3600), "sub": VAPID_SUBJECT}
    token = jwt.encode(claims, key, algorithm="ES256")
    return {"Authorization": f"vapid t={token}, k={b64u(raw_public(key.public_key()))}"}


async def send(session: aiohttp.ClientSession, sub: Dict[str, str], message: Dict[str, Any],
               key: ec.EllipticCurvePrivateKey) -> int:
    """Send one push; returns the push service's HTTP status (0 when it could not be reached). When it did not go
    through, the reason is left in ``sub["why"]`` for the caller's note (deliver)."""
    body = encrypt(json.dumps(message, separators=(",", ":")).encode(), sub["p256dh"], sub["auth"])
    headers = {**vapid_headers(sub["endpoint"], key), "TTL": str(TTL), "Content-Encoding": "aes128gcm",
               "Content-Type": "application/octet-stream", "Urgency": "high"}
    try:
        async with session.post(sub["endpoint"], data=body, headers=headers, timeout=TIMEOUT) as r:
            if not 200 <= r.status < 300:
                sub["why"] = _reason(await _words(r))
            return r.status
    except (aiohttp.ClientError, OSError, TimeoutError) as e:
        logger.warning("push: could not reach the push service: %s", type(e).__name__)
        sub["why"] = type(e).__name__
        return 0


async def _words(r: aiohttp.ClientResponse) -> str:
    try:
        return (await r.content.read(2000)).decode("utf-8", "replace")
    except (aiohttp.ClientError, OSError, TimeoutError):
        return ""


def _reason(text: str) -> str:
    """The push service's own words, short, without addresses or tokens (a subscription's address is a secret)."""
    text = re.sub(r"<[^>]*>", " ", text)
    text = re.sub(r"https?://\S+", "…", text)
    return " ".join(re.sub(r"[\w:.+/=-]{32,}", "…", text).split())[:200]


async def deliver(store: Any, session: aiohttp.ClientSession, sub: Dict[str, Any], message: Dict[str, Any],
                  key: ec.EllipticCurvePrivateKey) -> int:
    """``send``, and what did not get through is logged and kept; a phone that is gone is marked so."""
    status = await send(session, sub, message, key)
    if not isinstance(status, int) or 200 <= status < 300:
        return status
    why = str(sub.get("why") or "")
    if status in (404, 410):
        if store.mark_gone(sub["pushkey"], sub["endpoint"]):
            store.note(sub, "gone", status, why)
            logger.info("push: a device of %s is gone; it can renew itself", sub["username"])
        store.note(sub, "missed", status)
    else:
        store.note(sub, "refused" if status else "unreachable", status, why)
        if status:
            logger.warning("push: an alert to a device of %s was refused: HTTP %s %s", sub["username"], status, why)
    return status


# ── what a Matrix notification becomes ───────────────────────────────────────────────────────

def conversation_of(notification: Mapping[str, Any]) -> Optional[str]:
    """Which conversation of the chat a message is in, for the app to open on: the id of its thread's first message, or
    "main", or None when not told. Read from the part of the event that is not encrypted (``m.relates_to``, as
    is_edit does): the Matrix server hands over the event's content with the push, so nothing is fetched and no token is
    used. An id is not content; it goes only to the person's own devices, as the event id already does."""
    content = notification.get("content")
    if not isinstance(content, Mapping):
        return None
    relation = content.get("m.relates_to")
    rel_type = relation.get("rel_type") if isinstance(relation, Mapping) else None
    if rel_type == "m.thread":
        root = relation.get("event_id")
        return root if isinstance(root, str) and root.startswith("$") and len(root) <= 255 else None
    # No relation, or a plain reply (m.in_reply_to): in Main. Any other relation (a reaction, an edit, a reference) tells nothing.
    return None if rel_type else "main"


def message_for(notification: Dict[str, Any], private: bool = False, said: Optional[str] = None) -> Dict[str, Any]:
    """Who wrote, where, and the chat to open. The content of a Matrix message is encrypted and not
    read; ``said`` is what an agent told Logos it wrote (alert_text.py), shown instead of "New message".
    ``private`` (the person's choice in Settings › Notifications › What an alert shows): not even who or where, only
    "Logos · New message"."""
    room = str(notification.get("room_id") or "")
    if not notification.get("event_id"):
        return {"clear": room, "unread": int((notification.get("counts") or {}).get("unread") or 0)}
    # The chat at that very message (4 Dec: a tapped agent reply opens the chat scrolled to it, chat-mx.js
    # jumpTo). An event id is not secret, even in an encrypted room; the words never go in the address.
    link = f"#/chat/room/{room}?event={quote(str(notification['event_id']), safe='')}"
    conv = conversation_of(notification)
    where = {"conv": conv} if conv else {}
    who = str(notification.get("sender_display_name") or notification.get("sender") or "Someone")
    room_name = str(notification.get("room_name") or "")
    unread = int((notification.get("counts") or {}).get("unread") or 0)
    words = "New message" if unread <= 1 else f"{unread} new messages"
    if private:
        return {"title": "Logos", "body": words, "room": room, "link": link, "event": str(notification["event_id"]), "unread": unread, **where}
    if said:
        words = said
    return {"title": room_name or who, "body": f"{who}: {words}" if room_name else words,
            "room": room, "link": link, "event": str(notification["event_id"]), "unread": unread, **where}


def alerts_private(username: str) -> bool:
    """The person chose "Nothing but New message" for their phone alerts (prefs.alerts == "private")."""
    try:
        from gateway.auth import db as auth_db
        from gateway.dashboard_api import prefs_of
        user = auth_db.get_user_by_username(username) if username else None
        return bool(user) and prefs_of(str(user["id"])).get("alerts") == "private"
    except Exception:                                    # pragma: no cover - a lookup that fails keeps the default
        logger.warning("push: could not read %s's alert choice", username, exc_info=True)
        return False


def is_edit(notification: Mapping[str, Any]) -> bool:
    """A change to a message already sent (Matrix ``m.replace``), not a new one: never an alert of its own. An agent
    whose answers are written into the chat as they come (docs/streaming.md) edits its message every second or two,
    and the phone was already told when the message began. Matrix servers hold these back themselves
    (``.m.rule.suppress_edits``); this is for one that does not. Read from the part of the event that is not
    encrypted: who an event is about (``m.relates_to``) stays readable in an encrypted room."""
    content = notification.get("content")
    relation = content.get("m.relates_to") if isinstance(content, Mapping) else None
    return isinstance(relation, Mapping) and relation.get("rel_type") == "m.replace"


def from_agent(notification: Dict[str, Any]) -> bool:
    """An agent's Matrix account is ``@<name>-agent:<server>``; a person's is not."""
    return "-agent:" in str(notification.get("sender") or "")


# Private alerts (Settings › Notifications › What an alert shows: Nothing): every kind says only "Logos" and what kind
# of thing it is, never a title, a name, a group or an agent. The whole of it shows once the alert is tapped.
PRIVATE_WORDS = {
    "agent_messages": "New message", "people_messages": "New message", "speaker_chat": "New message",
    "calendar_alerts": "A reminder", "timers": "A timer is done",
    "requests": "Something needs you", "network": "Something needs you",
    "speaker": "A safety alert", "permissions": "A change to your agent", "voice": "About your voice print",
    "account": "A change to your account",
}
PRIVATE_DEFAULT = "Something on the noticeboard"
PRIVATE_KEEP = ("link", "room", "clear", "unread", "event", "conv", "stop")       # where a tap goes, and what to clear: never shown


def private_message(group: str, message: Mapping[str, Any]) -> Dict[str, Any]:
    """``message`` as a private alert: only "Logos" and the kind's words (PRIVATE_WORDS); a tap still opens it."""
    if message.get("clear"):
        return {k: message[k] for k in PRIVATE_KEEP if k in message}
    out = {k: message[k] for k in PRIVATE_KEEP if k in message}
    out.update(title="Logos", body=PRIVATE_WORDS.get(str(group or ""), PRIVATE_DEFAULT))
    return out


async def send_to(app: Any, username: str, group: str, message: Dict[str, Any]) -> int:
    """A phone alert of kind ``group`` (notify_prefs.GROUPS) to each of the person's devices, unless they made
    that kind quiet or off, or paused alerts. Returns how many were sent; the caller handles errors.

    The one way every kind of alert but a chat message reaches a phone: a person with private alerts
    (alerts_private) gets only "Logos" and the kind's words (private_message), whatever the caller wrote."""
    from gateway import notify_prefs
    store, session = app.get("push_store"), app.get("push_session")
    if store is None or session is None or not notify_prefs.wants_push(username, group):
        return 0
    if alerts_private(username):
        message = private_message(group, message)
    key, sent = store.vapid_key(), 0
    for d in store.devices(username):
        sub = store.get(d["pushkey"])
        if sub:
            await deliver(store, session, sub, message, key)
            sent += 1
    if isinstance(store, Store):
        for d in store.gone(username):
            store.note({"username": username, "device": d["device"]}, "missed")
    if sent and not message.get("clear"):
        _note_shown(app, username, str(message.get("room") or "logos")[:120], str(message.get("link") or ""))
    return sent


# ── alerts taken back ────────────────────────────────────────────────────────────────
# Which alerts send_to put on each person's phones and nothing has taken back yet: {login: [tag, …]}, the newest
# SHOWN_MOST of them, kept in push-shown.json beside push.db so a restart does not forget them. An alert is taken
# back (take_back: clear_on for its tag) when what it was about is over (a request answered, a suggestion added or
# discarded, a timer stopped, a problem gone) and, all of a person's at once, when they look at Notifications.
# Chat messages are not here: they do not come through send_to, and the page takes theirs away when the chat is read.
# Where each of them leads is kept too (22 Dec, {login: {tag: link}} under LINKS_KEY in the same file): a person who
# opens that screen in Logos has seen what the alert was about, so it is taken back then (handle_looked with ``at``).
SHOWN_MOST = 200
CLEAR_TOGETHER = 25
LINKS_KEY = ""                     # no login is empty


def same_screen(link: str, at: str) -> bool:
    """Whether the screen ``at`` (a page's #/… address) is where ``link`` leads: the same path, and the same
    ``?…`` when the link has one (a section of a page is not the whole page). Notifications is never one: looking
    there takes every alert back already."""
    def parts(text: str):
        path, _, query = unquote(str(text or "")).partition("?")
        return path.rstrip("/"), query
    (lp, lq), (ap, aq) = parts(link), parts(at)
    if not lp.startswith("#/") or lp in ("#/noticeboard", "#/notifications"):
        return False
    return lp == ap and (not lq or lq == aq)


def _links(app: Any) -> Dict[str, Dict[str, str]]:
    _shown(app)
    return app["push_links"]


def links_out(app: Any, username: str) -> list:
    """Where the alerts still out for the person lead: the links, each once. [] without push. Never raises."""
    try:
        have = _shown(app).get(username) or []
        return sorted({link for t, link in (_links(app).get(username) or {}).items() if t in have})
    except Exception:
        return []


def tags_at(app: Any, username: str, at: str) -> list:
    """The alerts still out for the person that lead to the screen ``at``."""
    have = _shown(app).get(username) or []
    return [t for t, link in (_links(app).get(username) or {}).items() if t in have and same_screen(link, at)]


def _shown(app: Any) -> Dict[str, list]:
    if "push_shown" not in app:
        got: Any = {}
        try:
            got = json.loads((Path(app["push_folder"]) / "push-shown.json").read_text(encoding="utf-8"))
        except (OSError, ValueError, KeyError, TypeError):
            got = {}
        app["push_shown"] = {str(k): [str(t) for t in v][-SHOWN_MOST:] for k, v in got.items() if isinstance(v, list)} \
            if isinstance(got, dict) else {}
        links = got.get(LINKS_KEY) if isinstance(got, dict) else None
        app["push_links"] = {str(u): {str(t): str(l) for t, l in v.items() if t in app["push_shown"].get(str(u), ())}
                             for u, v in links.items() if isinstance(v, dict)} if isinstance(links, dict) else {}
    app.setdefault("push_links", {})
    return app["push_shown"]


def _save_shown(app: Any) -> None:
    try:
        path = Path(app["push_folder"]) / "push-shown.json"
        tmp = path.with_suffix(".tmp")
        links = {u: {t: l for t, l in v.items() if t in app["push_shown"].get(u, ())} for u, v in (app.get("push_links") or {}).items()}
        app["push_links"] = {u: v for u, v in links.items() if v}
        tmp.write_text(json.dumps({**app["push_shown"], **({LINKS_KEY: app["push_links"]} if app["push_links"] else {})}), encoding="utf-8")
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except (OSError, KeyError, TypeError):
        pass                                           # kept in memory only


def _note_shown(app: Any, username: str, tag: str, link: str = "") -> None:
    tags = _shown(app).setdefault(username, [])
    if link:
        app["push_links"].setdefault(username, {})[tag] = link[:300]
    else:
        (app["push_links"].get(username) or {}).pop(tag, None)
    if tag in tags:
        tags.remove(tag)
    tags.append(tag)
    del tags[:-SHOWN_MOST]
    _save_shown(app)


async def take_back(app: Any, username: Optional[str], tags: Optional[Any] = None) -> int:
    """Take alerts off the phone: those with ``tags`` (sent even when not noted: a tag costs nothing to clear), or with
    none given every alert noted for the person. ``username`` None: everyone who was sent one of ``tags`` (a request
    answered by one of its approvers is over for all of them). Never raises. Returns how many clears were sent."""
    shown, sent = _shown(app), 0
    people = [username] if username else [u for u, have in shown.items() if set(have) & set(tags or ())]
    for who in people:
        have = shown.get(who) or []
        todo = list(tags) if tags is not None else list(have)
        # One tag: a push of its own. Several: CLEAR_TOGETHER to a push (a push holds about 4 kB), so a phone with
        # no Logos open gets few pushes that show nothing.
        for part in ([todo] if len(todo) == 1 else [todo[i:i + CLEAR_TOGETHER] for i in range(0, len(todo), CLEAR_TOGETHER)]):
            try:
                sent += await clear_on(app, who, part[0] if len(part) == 1 else part)
            except Exception as e:
                logger.info("push: an alert was not taken back (%s)", type(e).__name__)
        for tag in todo:
            if tag in have:
                have.remove(tag)
        if who in shown and not shown[who]:
            shown.pop(who, None)
    if people:
        _save_shown(app)
    return sent


async def handle_looked(request: web.Request) -> web.Response:
    """POST /api/v2/push/looked: the person is looking at Notifications (noticeboard.js), so the alerts still on
    their phones are taken back: every phone of theirs, not only the one in their hand."""
    from gateway.dashboard_api import _user
    user = _user(request)
    try:
        body = await request.json() if request.can_read_body else None
    except Exception:
        body = None
    at = body.get("at") if isinstance(body, dict) else None
    if at is not None:
        # 22 Dec: on any other screen, only the alerts that lead to it (app.js): what they were about has been seen.
        tags = tags_at(request.app, user["username"], at) if isinstance(at, str) and len(at) <= 600 else []
        return web.json_response({"taken_back": await take_back(request.app, user["username"], tags) if tags else 0})
    return web.json_response({"taken_back": await take_back(request.app, user["username"])})


async def take_back_noted(app: Any, username: str, tags: Any) -> int:
    """take_back for those of ``tags`` that are still out for the person: nothing is sent for the others."""
    have = set(_shown(app).get(username) or [])
    todo = [t for t in tags if t in have]
    return await take_back(app, username, todo) if todo else 0


def _apple(endpoint: str) -> bool:
    """A Safari / iPhone subscription: WebKit ends a subscription whose pushes show nothing."""
    host = (urlsplit(str(endpoint or "")).hostname or "").lower()
    return host == "push.apple.com" or host.endswith(".push.apple.com")


async def clear_on(app: Any, username: str, tag: Any) -> int:
    """Take an alert back (14 Dec: a draft no longer waiting): a push that shows nothing, ``{"clear": tag}``, which the
    service worker answers by closing the notification with that tag (sw.js). It carries no words, so it goes
    whatever the person muted or paused (it never buzzes), private alerts or not; never to Apple's push service (see
    ``_apple``: there the page takes the alert away when Logos is opened, push.js clearRoom). Returns how many were sent."""
    store, session = app.get("push_store"), app.get("push_session")
    if store is None or session is None or not tag:
        return 0
    key, sent = store.vapid_key(), 0
    for d in store.devices(username):
        sub = store.get(d["pushkey"])
        if sub and not _apple(sub.get("endpoint") or ""):
            await deliver(store, session, sub, {"clear": [str(t)[:120] for t in tag] if isinstance(tag, (list, tuple)) else str(tag)[:120]}, key)
            sent += 1
    return sent


# ── a chat muted but for mentions ────────────────────────────────────────────────────────────
# Messages are end-to-end encrypted, so the Matrix server cannot tell whether one names you (its own mention rules
# see only ciphertext). Logos knows it three ways: the server's own highlight (an unencrypted room), an agent's words
# (alert_text.py: the first words it sent), and, for a person's message, a note from the sender's own Logos page
# (POST /api/v2/push/mentions) naming who it mentions or answers: kept in memory for two minutes, used only when the
# Matrix server says the message is from that very person.
MENTION_WAIT_S = 2.5


def person_names(username: str) -> list:
    """What names this person in a message: their display name and login."""
    names = [username]
    try:
        from gateway.auth import db as auth_db
        user = auth_db.get_user_by_username(username) if username else None
        if user and user.get("display_name"):
            names.append(str(user["display_name"]))
    except Exception:                                    # pragma: no cover - the login alone still counts
        logger.warning("push: could not read %s's name", username, exc_info=True)
    return names


def mentions_person(who: str, highlight: bool, said: Optional[str], hinted: set) -> bool:
    """Whether this message names or answers ``who``: the Matrix server's highlight for their device, their name in
    an agent's words, or the sender's page's note."""
    from gateway import notify_prefs
    return bool(highlight) or who.lower() in hinted or notify_prefs.names_person(said or "", person_names(who))


def _localpart(mxid: str) -> str:
    return str(mxid or "").lstrip("@").split(":", 1)[0].lower()


async def mentioned_by_sender(app: Any, notification: Mapping[str, Any]) -> set:
    """The logins a person's message mentions or answers, from their own page's note (handle_mentions)."""
    kept = app.get("push_mentions")
    event_id = str(notification.get("event_id") or "")
    if kept is None or not event_id:
        return set()
    got = await kept.wait(event_id, MENTION_WAIT_S)
    if not got or got[0] != _localpart(str(notification.get("sender") or "")):
        return set()
    return {u for u in got[1].split(",") if u}


async def handle_mentions(request: web.Request) -> web.Response:
    """POST /api/v2/push/mentions {event_id, users: [Matrix IDs or logins]} — from the sender's page, just after it
    sent a message that names or answers those people (chat-mx.js)."""
    from gateway.dashboard_api import _user
    user = _user(request)
    try:
        body = await request.json()
        event_id = str(body["event_id"])
        users = [_localpart(str(u)) for u in body.get("users") or []][:20]
    except (ValueError, KeyError, TypeError, AttributeError):
        return web.json_response({"error": "bad_request"}, status=400)
    if not event_id.startswith("$") or len(event_id) > 255:
        return web.json_response({"error": "bad_request"}, status=400)
    users = [u for u in users if u and len(u) <= 64 and u != str(user["username"]).lower()]
    if users:
        request.app["push_mentions"].put(event_id, str(user["username"]).lower(), ",".join(users))
    return web.json_response({"kept": len(users)})


def trusted(remote: Optional[str]) -> bool:
    try:
        ip = ipaddress.ip_address(remote or "")
    except ValueError:
        return False
    return any(ip in n for n in TRUSTED)


# ── HTTP ─────────────────────────────────────────────────────────────────────────────────────

def _subscription(body: Any) -> Tuple[str, str, str]:
    """(endpoint, p256dh, auth) of a PushSubscription.toJSON(); raises ValueError, KeyError or TypeError."""
    sub = body["subscription"]
    endpoint, keys = str(sub["endpoint"]), sub["keys"]
    p256dh, auth = str(keys["p256dh"]), str(keys["auth"])
    if urlsplit(endpoint).scheme != "https" or len(unb64u(p256dh)) != 65 or len(unb64u(auth)) != 16:
        raise ValueError("bad subscription")
    return endpoint, p256dh, auth


def _store(request: web.Request) -> Store:
    return request.app["push_store"]


def gateway_url(request: web.Request) -> str:
    """Where the Matrix server posts: this dashboard, on the Docker bridge."""
    if os.getenv("LOGOS_PUSH_GATEWAY_URL"):
        return os.environ["LOGOS_PUSH_GATEWAY_URL"]
    host = "172.17.0.1"
    runtime = request.app.get("sandbox_backend")
    try:
        from gateway import agent_chat
        from gateway.matrix_host import MatrixHost
        rt = agent_chat.runtime_of(runtime)
        if rt is not None:
            host = MatrixHost(rt).bind_address()
    except Exception:
        pass
    return f"http://{host}:{os.getenv('LOGOS_PORT') or '8091'}{NOTIFY_PATH}"


async def handle_key(request: web.Request) -> web.Response:
    """GET /api/v2/push — the public key to subscribe with, the gateway for the Matrix pusher, and
    which of your devices have notifications on; ``gone``: those whose subscription ended, with the one that did."""
    from gateway.dashboard_api import _user
    user = _user(request)
    return web.json_response({"public_key": _store(request).public_key(), "app_id": APP_ID,
                              "gateway_url": gateway_url(request), "devices": _store(request).devices(user["username"]),
                              "gone": [{"pushkey": d["pushkey"], "endpoint": d["endpoint"]} for d in _store(request).gone(user["username"])]})


async def handle_subscribe(request: web.Request) -> web.Response:
    """POST /api/v2/push/subscribe {subscription: PushSubscription.toJSON(), device} -> {pushkey}."""
    from gateway.dashboard_api import _user
    user = _user(request)
    try:
        body = await request.json()
        endpoint, p256dh, auth = _subscription(body)
    except (ValueError, KeyError, TypeError):
        return web.json_response({"error": "bad_subscription"}, status=400)
    pushkey = _store(request).add(user["username"], endpoint, p256dh, auth, str(body.get("device") or ""))
    _store(request).note({"username": user["username"], "device": str(body.get("device") or "")[:80]}, "on")
    logger.info("push: notifications on for %s (%s)", user["username"], body.get("device") or "a device")
    return web.json_response({"pushkey": pushkey})


async def handle_renew(request: web.Request) -> web.Response:
    """POST /api/v2/push/renew {pushkey, subscription}: the phone's service worker, with no page open, gives its new
    subscription. It cannot read the page's CSRF cookie: the pushkey, random and known only to that phone and its
    person's login, is the word that shows the request is the phone's own."""
    from gateway.dashboard_api import _user
    user, store = _user(request), _store(request)
    try:
        body = await request.json()
        pushkey, (endpoint, p256dh, auth) = str(body["pushkey"]), _subscription(body)
    except (ValueError, KeyError, TypeError):
        return web.json_response({"error": "bad_subscription"}, status=400)
    if not store.renew(pushkey, user["username"], endpoint, p256dh, auth):
        return web.json_response({"error": "unknown_device"}, status=404)
    store.note(store.get(pushkey) or {}, "renewed")
    logger.info("push: a device of %s renewed itself", user["username"])
    return web.json_response({"ok": True})


async def handle_unsubscribe(request: web.Request) -> web.Response:
    """POST /api/v2/push/unsubscribe {pushkey}."""
    from gateway.dashboard_api import _user
    user = _user(request)
    try:
        pushkey = str((await request.json())["pushkey"])
    except (ValueError, KeyError, TypeError):
        return web.json_response({"error": "bad_request"}, status=400)
    return web.json_response({"removed": _store(request).remove(pushkey, user["username"])})


async def handle_test(request: web.Request) -> web.Response:
    """POST /api/v2/push/test {pushkey} — a test notification to one of your devices."""
    from gateway.dashboard_api import _user
    user = _user(request)
    try:
        pushkey = str((await request.json())["pushkey"])
    except (ValueError, KeyError, TypeError):
        return web.json_response({"error": "bad_request"}, status=400)
    sub = _store(request).get(pushkey)
    if not sub or sub["username"] != user["username"]:
        return web.json_response({"error": "unknown_device"}, status=404)
    status = await deliver(_store(request), request.app["push_session"], sub, {"title": "Test notification", "body": "Messages from your agents and groups will arrive like this.",
                                                           "link": "#/home", "room": "test"}, _store(request).vapid_key())
    return web.json_response({"sent": 200 <= status < 300, "status": status})


async def handle_notify(request: web.Request) -> web.Response:
    """POST /_matrix/push/v1/notify — from the Matrix server (push gateway API)."""
    if not trusted(request.remote):
        return web.json_response({"errcode": "M_FORBIDDEN"}, status=403)
    try:
        notification = (await request.json())["notification"]
        devices = list(notification.get("devices") or [])
    except (ValueError, KeyError, TypeError):
        return web.json_response({"errcode": "M_BAD_JSON"}, status=400)
    if is_edit(notification):
        return web.json_response({"rejected": []})
    store = _store(request)
    if "clear" in message_for(notification):
        # Only an unread count (the room was read). Android shows a generic notice for a push that shows
        # nothing, so none is sent: the page takes the room's notification away when it is opened.
        return web.json_response({"rejected": []})
    said: Optional[str] = None
    ours = [d for d in devices if d.get("app_id") == APP_ID and store.get(str(d.get("pushkey") or ""))]
    people = {store.get(str(d["pushkey"]))["username"] for d in ours}
    from gateway import alert_text
    event_id, sender = str(notification.get("event_id") or ""), str(notification.get("sender") or "")
    kept = request.app.get("alert_text")
    if kept is not None and people:
        # An agent's reply: its first words, if its plugin handed them over (alert_text.py). Waited for even when
        # every phone here has private alerts: the same note says whether it is an exchange at the house speaker.
        said = await alert_text.wait_words(kept, event_id, sender)
    writing = request.app.get("alert_writing")
    answer = writing.get(event_id, sender) if writing is not None and people else None
    if answer is not None:
        # Still being written into the chat (docs/streaming.md): the alert waits for the answer, the Matrix server
        # does not (it would hold back this person's other alerts, then send this one again).
        async def held() -> None:
            try:
                await writing.wait(answer)
                if answer["state"] != "drop":
                    await _alert(request.app, notification, ours, answer["words"] or said)
            except Exception:
                logger.warning("push: an alert held for its answer failed", exc_info=True)
        task = asyncio.ensure_future(held())
        request.app["push_held"].add(task)
        task.add_done_callback(request.app["push_held"].discard)
        rejected = [str(d.get("pushkey") or "") for d in devices
                    if d.get("app_id") == APP_ID and not store.get(str(d.get("pushkey") or ""))]
        return web.json_response({"rejected": rejected})
    return web.json_response({"rejected": await _alert(request.app, notification, devices, said)})


async def _alert(app: Any, notification: Dict[str, Any], devices: list, said: Optional[str]) -> list:
    """Send a chat message's alert to each device whose person wants it; returns the pushkeys that are gone.
    The choices are read here, so an alert held while its answer was written follows them as they are now."""
    from gateway import alert_text, notify_prefs
    store, rejected, key = app["push_store"], [], app["push_store"].vapid_key()
    event_id, sender = str(notification.get("event_id") or ""), str(notification.get("sender") or "")
    room = str(notification.get("room_id") or "")
    # Muting by kind (30 Nov): an agent's message, or a person's; each person's own choice.
    group = "agent_messages" if from_agent(notification) else "people_messages"
    hidden: Dict[str, bool] = {}
    wanted: Dict[str, bool] = {}
    # A chat muted on its own (notify_prefs chat_mutes, 1 Dec): all of it, or all but what names or answers you.
    subs = [store.get(str(d.get("pushkey") or "")) for d in devices if d.get("app_id") == APP_ID]
    people = {sub["username"] for sub in subs if sub}
    muted = {who: notify_prefs.chat_mute(notify_prefs.prefs_of_username(who), room) for who in people}
    mentions_only = any(m == "mentions" for m in muted.values())
    # An exchange at the house speaker posted in the chat (logos-speaker-chat, 2 Dec): its own line in
    # Settings › Notifications, and whose it was decides (notify_prefs.speaker_chat_alerts). Without the agent's
    # note it is an agent's message like any other. Matrix's .m.rule.suppress_notices never sees that the
    # answered-aloud ones are notices (m.notice): the content is encrypted, so they reach here too.
    speaker = alert_text.speaker_for(app.get("alert_speaker"), event_id, sender) if from_agent(notification) else None
    if speaker is not None:
        group = "speaker_chat"
        logger.info("push: an exchange at the house speaker%s", " (late answer)" if speaker["late"] else "")
    hinted: set = set()
    if mentions_only and not from_agent(notification):
        hinted = await mentioned_by_sender(app, notification)
    message = message_for(notification, said=said)
    if from_agent(notification):
        logger.info("push: an agent's reply, alert %s", "with its first words" if said else "says New message")
    for d in devices:
        pushkey = str(d.get("pushkey") or "")
        if d.get("app_id") != APP_ID:
            continue
        sub = store.get(pushkey)
        if sub and sub.get("gone") and time.time() - sub["gone"] > GONE_KEEP_S:
            store.remove(pushkey)
            sub = None
        if not sub:
            rejected.append(pushkey)
            continue
        who = sub.get("username") or ""
        if who not in wanted:
            wanted[who] = (notify_prefs.speaker_chat_alerts(notify_prefs.prefs_of_username(who), who, speaker["user"], speaker["late"])
                           if speaker is not None else notify_prefs.wants_push(who, group))
        if not wanted[who]:
            continue                                     # quiet, off or paused in Settings › Notifications
        if muted.get(who) == "all" or (muted.get(who) == "mentions" and not mentions_person(who, bool((d.get("tweaks") or {}).get("highlight")), said, hinted)):
            continue                                     # this chat is muted (the chat's menu)
        if sub.get("gone"):
            store.note(sub, "missed")
            continue
        if who not in hidden:
            hidden[who] = alerts_private(who)
        await deliver(store, app["push_session"], sub, message_for(notification, True) if hidden[who] else message, key)
    return rejected


async def _session(app: web.Application):
    app["push_session"] = aiohttp.ClientSession()
    yield
    if app["push_held"]:                            # alerts waiting for an answer to be written: out now, as it is
        app["alert_writing"].release()
        await asyncio.wait(set(app["push_held"]), timeout=5)
    await app["push_session"].close()


def register(app: web.Application, folder: Path) -> None:
    """Routes; call before the Matrix pass-through's catch-all /_matrix/ route."""
    from gateway.auth.middleware import require_csrf
    app["push_store"] = Store(folder)
    app["push_folder"] = str(folder)
    from gateway.alert_text import Kept
    app["push_held"] = set()                        # alerts held while an agent writes its answer
    app["push_mentions"] = Kept()                   # event id -> (sender's login, who it mentions), two minutes
    app.cleanup_ctx.append(_session)
    app.router.add_post(NOTIFY_PATH, handle_notify)
    app.router.add_get("/api/v2/push", handle_key)
    app.router.add_post("/api/v2/push/subscribe", require_csrf(handle_subscribe))
    app.router.add_post("/api/v2/push/renew", handle_renew)                     # its own check, no CSRF
    app.router.add_post("/api/v2/push/unsubscribe", require_csrf(handle_unsubscribe))
    app.router.add_post("/api/v2/push/test", require_csrf(handle_test))
    app.router.add_post("/api/v2/push/looked", require_csrf(handle_looked))
    app.router.add_post("/api/v2/push/mentions", require_csrf(handle_mentions))


def main(folder: str) -> None:
    """What did not get through to the phones, newest first."""
    for r in Store(Path(folder)).history():
        at = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(r["at"]))
        print(at, r["username"], f"({r['device']})", r["what"], r["status"] or "", r["why"] or "")


if __name__ == "__main__":
    import sys
    main(sys.argv[1] if len(sys.argv) > 1 else os.path.expanduser("~/.logos"))
