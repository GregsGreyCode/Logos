"""F37: the dashboard as the Matrix push gateway for its web app (gateway/push.py)."""
import asyncio
import json

import aiohttp
import jwt
import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from gateway import push


def phone():
    """A browser's push subscription keys: (private key, p256dh, auth)."""
    key = ec.generate_private_key(ec.SECP256R1())
    return key, push.b64u(push.raw_public(key.public_key())), push.b64u(b"0123456789abcdef")


def decrypt(body: bytes, key, auth: str) -> bytes:
    """The browser's side of RFC 8291, written out from the RFC (not from push.py)."""
    salt, rs, idlen = body[:16], int.from_bytes(body[16:20], "big"), body[20]
    as_public = body[21:21 + idlen]
    assert rs == 4096 and idlen == 65
    ua_public = push.raw_public(key.public_key())
    shared = key.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), as_public))
    h = lambda s, i, info, n: HKDF(algorithm=hashes.SHA256(), length=n, salt=s, info=info).derive(i)
    ikm = h(push.unb64u(auth), shared, b"WebPush: info\x00" + ua_public + as_public, 32)
    cek, nonce = h(salt, ikm, b"Content-Encoding: aes128gcm\x00", 16), h(salt, ikm, b"Content-Encoding: nonce\x00", 12)
    plain = AESGCM(cek).decrypt(nonce, body[21 + idlen:], None)
    assert plain.endswith(b"\x02")
    return plain[:-1]


def test_a_push_decrypts_on_the_phone():
    key, p256dh, auth = phone()
    body = push.encrypt(b'{"title":"Gary\'s agent"}', p256dh, auth)
    assert decrypt(body, key, auth) == b'{"title":"Gary\'s agent"}'
    assert push.encrypt(b"x", p256dh, auth) != push.encrypt(b"x", p256dh, auth)      # fresh salt and key each time
    with pytest.raises(ValueError):
        push.encrypt(b"x" * 5000, p256dh, auth)


def test_vapid_is_signed_for_the_push_service_and_names_no_one(tmp_path):
    store = push.Store(tmp_path)
    key = store.vapid_key()
    h = push.vapid_headers("https://fcm.googleapis.com/fcm/send/abc", key, now=1_000_000)
    t, k = h["Authorization"].removeprefix("vapid t=").split(", k=")
    assert k == store.public_key()
    claims = jwt.decode(t, key.public_key(), algorithms=["ES256"], audience="https://fcm.googleapis.com",
                        options={"verify_exp": False})
    assert claims["sub"] == push.VAPID_SUBJECT and "@logos.invalid" in claims["sub"] and claims["exp"] == 1_000_000 + 43200


def test_the_key_is_made_once_and_kept_private(tmp_path):
    a = push.Store(tmp_path).public_key()
    assert push.Store(tmp_path).public_key() == a
    assert (tmp_path / "push-vapid.pem").stat().st_mode & 0o777 == 0o600


def test_subscriptions(tmp_path):
    s = push.Store(tmp_path)
    k1 = s.add("gary", "https://push.example/1", "p", "a", "Pixel")
    k2 = s.add("gary", "https://push.example/1", "p", "a", "Pixel")          # the same phone again: one entry
    assert s.get(k1) is None and s.get(k2)["device"] == "Pixel"
    assert not s.remove(k2, "bela") and s.remove(k2, "gary") and s.get(k2) is None


def test_what_a_notification_says():
    dm = push.message_for({"event_id": "$e", "room_id": "!r", "sender": "@gary-agent:x", "sender_display_name": "Gary's agent",
                           "content": {"body": "SECRET"}, "counts": {"unread": 1}})
    assert dm == {"title": "Gary's agent", "body": "New message", "room": "!r", "link": "#/chat/room/!r?event=%24e",
                  "event": "$e", "unread": 1, "conv": "main"}
    group = push.message_for({"event_id": "$e", "room_id": "!g", "room_name": "Household Group", "sender_display_name": "Béla",
                              "counts": {"unread": 3}})
    assert group["title"] == "Household Group" and group["body"] == "Béla: 3 new messages"
    assert "SECRET" not in json.dumps(dm)
    assert push.message_for({"room_id": "!r", "counts": {"unread": 0}}) == {"clear": "!r", "unread": 0}


def test_only_the_docker_bridge_and_this_machine_may_post():
    assert push.trusted("172.17.0.3") and push.trusted("127.0.0.1") and push.trusted("::1")
    assert not push.trusted("192.0.2.50") and not push.trusted("100.64.1.2") and not push.trusted("") and not push.trusted(None)


@pytest.fixture
def app(tmp_path, monkeypatch):
    sent = []

    async def fake_send(session, sub, message, key):
        sent.append((sub["pushkey"], message))
        return 410 if sub["device"] == "gone" else 201
    monkeypatch.setattr(push, "send", fake_send)
    a = web.Application()
    push.register(a, tmp_path)
    a["sent"] = sent
    return a


def post(app, body):
    async def run():
        async with TestClient(TestServer(app)) as client:
            r = await client.post(push.NOTIFY_PATH, json=body)
            return r.status, await r.json()
    return asyncio.run(run())


def test_notify_sends_to_each_known_phone_and_rejects_the_rest(app):
    store = app["push_store"]
    good = store.add("gary", "https://push.example/1", "p", "a", "Pixel")
    gone = store.add("gary", "https://push.example/2", "p", "a", "gone")
    status, out = post(app, {"notification": {
        "event_id": "$e", "room_id": "!r", "sender_display_name": "Gary's agent", "counts": {"unread": 1},
        "devices": [{"app_id": "logos.web", "pushkey": good}, {"app_id": "logos.web", "pushkey": gone},
                    {"app_id": "logos.web", "pushkey": "unknown"}, {"app_id": "im.vector.app", "pushkey": "element"}]}})
    assert status == 200
    assert out["rejected"] == ["unknown"]                         # the gone one keeps its pusher: it may renew itself
    assert [k for k, _ in app["sent"]] == [good, gone]
    assert app["sent"][0][1]["title"] == "Gary's agent"
    assert store.get(gone)["gone"] and not store.get(good)["gone"]
    assert [d["pushkey"] for d in store.devices("gary")] == [good] and [d["pushkey"] for d in store.gone("gary")] == [gone]


GOOD_KEYS = {"p256dh": push.b64u(b"\x04" + b"k" * 64), "auth": push.b64u(b"a" * 16)}


def _to(pushkey):
    return {"notification": {"event_id": "$e", "room_id": "!r", "sender_display_name": "Gary's agent", "counts": {"unread": 1},
                             "devices": [{"app_id": "logos.web", "pushkey": pushkey}]}}


def test_a_phone_that_is_gone_renews_itself_under_the_same_pushkey(app, monkeypatch):
    from gateway import dashboard_api
    who = {"username": "gary"}
    monkeypatch.setattr(dashboard_api, "_user", lambda request: who)
    store = app["push_store"]
    key = store.add("gary", "https://push.example/old", "p", "a", "gone")

    async def run():
        async with TestClient(TestServer(app)) as c:
            async def renew(**over):
                body = {"pushkey": key, "subscription": {"endpoint": "https://push.example/new", "keys": GOOD_KEYS}, **over}
                return (await c.post("/api/v2/push/renew", json=body)).status
            await c.post(push.NOTIFY_PATH, json=_to(key))
            r = await c.post(push.NOTIFY_PATH, json=_to(key))
            assert await r.json() == {"rejected": []} and len(app["sent"]) == 1      # not tried again while gone
            info = await (await c.get("/api/v2/push")).json()
            assert info["devices"] == [] and info["gone"] == [{"pushkey": key, "endpoint": "https://push.example/old"}]
            assert await renew(pushkey="guess") == 404
            assert await renew(subscription={"endpoint": "http://x", "keys": GOOD_KEYS}) == 400
            who["username"] = "bela"
            assert await renew() == 404                                              # another person's login
            who["username"] = "gary"
            assert store.get(key)["gone"] and await renew() == 200
            assert not store.get(key)["gone"] and store.get(key)["endpoint"] == "https://push.example/new"
            await c.post(push.NOTIFY_PATH, json=_to(key))
            assert len(app["sent"]) == 2
    asyncio.run(run())
    assert [h["what"] for h in reversed(store.history())][:4] == ["gone", "missed", "missed", "renewed"]
    # an answer about the old subscription that comes after the renewal does not mark the new one
    assert store.renew(key, "gary", "https://push.example/newer", "p", "a")
    assert not store.mark_gone(key, "https://push.example/new") and not store.get(key)["gone"]


def test_a_phone_gone_for_long_is_forgotten_and_its_pusher_dropped(app, monkeypatch):
    store = app["push_store"]
    key = store.add("gary", "https://push.example/old", "p", "a", "Pixel")
    store.mark_gone(key, "https://push.example/old")
    monkeypatch.setattr(push, "GONE_KEEP_S", -1)
    assert post(app, _to(key))[1] == {"rejected": [key]} and store.get(key) is None and app["sent"] == []


def test_a_store_from_before_keeps_its_phones(tmp_path):
    import sqlite3
    with sqlite3.connect(tmp_path / "push.db") as c:
        c.execute("CREATE TABLE subs (pushkey TEXT PRIMARY KEY, username TEXT NOT NULL, endpoint TEXT NOT NULL, "
                  "p256dh TEXT NOT NULL, auth TEXT NOT NULL, device TEXT, created INTEGER)")
        c.execute("INSERT INTO subs VALUES ('k', 'gary', 'https://push.example/1', 'p', 'a', 'Pixel', 1)")
    push.Store(tmp_path)
    store = push.Store(tmp_path)
    assert [d["pushkey"] for d in store.devices("gary")] == ["k"] and store.usernames() == ["gary"]
    assert store.add("gary", "https://push.example/2", "p", "a")


def test_every_refusal_is_kept_with_its_reason_and_nothing_secret(tmp_path, monkeypatch, caplog):
    store = push.Store(tmp_path)
    keys = ec.generate_private_key(ec.SECP256R1())
    token = "f" * 90
    answers = {"/refused": (403, f"<b>bad key</b> for https://push.example/{token} {token}"), "/gone": (410, "expired"), "/ok": (201, "")}

    async def service(request):
        status, text = answers[request.path]
        return web.Response(status=status, text=text)

    async def run():
        a = web.Application()
        a.router.add_post("/{x}", service)
        async with TestServer(a) as srv, aiohttp.ClientSession() as session:
            for path in answers:
                k = store.add("gary", str(srv.make_url(path)), push.b64u(push.raw_public(keys.public_key())), push.b64u(b"a" * 16), "Pixel")
                await push.deliver(store, session, store.get(k), {"title": "SECRET", "body": "SECRET"}, store.vapid_key())
            k = store.add("gary", "http://127.0.0.1:1/x", push.b64u(push.raw_public(keys.public_key())), push.b64u(b"a" * 16), "Pixel")
            assert await push.deliver(store, session, store.get(k), {"title": "SECRET"}, store.vapid_key()) == 0
    asyncio.run(run())
    kept = list(reversed(store.history()))
    assert [(h["what"], h["status"]) for h in kept] == [("refused", 403), ("gone", 410), ("missed", 410), ("unreachable", 0)]
    assert kept[0]["why"] == "bad key for … …" and "HTTP 403 bad key" in caplog.text
    assert "SECRET" not in json.dumps(kept) and token not in caplog.text
    monkeypatch.setattr(push, "HISTORY_KEEP_S", -1)
    store.note({"username": "gary"}, "on")
    assert [h["what"] for h in store.history()] == ["on"]


def test_an_edit_of_a_message_is_never_an_alert_of_its_own(app):
    # An agent writing its answer into the chat as it comes edits one message again and again (docs/streaming.md).
    good = app["push_store"].add("gary", "https://push.example/1", "p", "a", "Pixel")
    base = {"event_id": "$edit", "room_id": "!r", "sender": "@gary-agent:test", "counts": {"unread": 1},
            "devices": [{"app_id": "logos.web", "pushkey": good}, {"app_id": "logos.web", "pushkey": "unknown"}]}
    edit = {"algorithm": "m.megolm.v1.aes-sha2", "ciphertext": "x", "m.relates_to": {"rel_type": "m.replace", "event_id": "$first"}}
    status, out = post(app, {"notification": {**base, "type": "m.room.encrypted", "content": edit}})
    assert status == 200 and out == {"rejected": []} and app["sent"] == []
    assert push.is_edit({"content": edit}) and not push.is_edit({}) and not push.is_edit({"content": "x"})
    # A reply, a message in a conversation, and a message with no content told are not edits: alerts as before
    # (test_notify_sends_to_each_known_phone_and_rejects_the_rest).
    for content in ({"ciphertext": "x", "m.relates_to": {"m.in_reply_to": {"event_id": "$q"}}},
                    {"ciphertext": "x", "m.relates_to": {"rel_type": "m.thread", "event_id": "$root"}}, {"ciphertext": "x"}):
        assert not push.is_edit({"content": content})


def test_notify_from_elsewhere_is_refused(app, monkeypatch):
    monkeypatch.setattr(push, "trusted", lambda remote: False)
    status, _ = post(app, {"notification": {"devices": []}})
    assert status == 403 and app["sent"] == []


def test_the_alert_opens_the_chat_at_that_message():
    # 4 Dec: a tapped agent reply scrolls to it. The event id goes in the address (encoded: v3 ids hold + and /),
    # never the words, private alerts too.
    n = {"event_id": "$Ab+c/d=e", "room_id": "!r:x", "sender": "@gary-agent:x", "counts": {"unread": 1},
         "content": {"body": "SECRET words"}}
    for msg in (push.message_for(n), push.message_for(n, private=True), push.message_for(n, said="Your dentist moved")):
        assert msg["event"] == "$Ab+c/d=e"
        assert msg["link"] == "#/chat/room/!r:x?event=%24Ab%2Bc%2Fd%3De"
        assert "SECRET" not in msg["link"] and "dentist" not in msg["link"]
    # the link the page gets back decodes to the very id
    from urllib.parse import parse_qs
    assert parse_qs(push.message_for(n)["link"].split("?", 1)[1])["event"] == ["$Ab+c/d=e"]


def test_a_read_room_sends_nothing(app):
    store = app["push_store"]
    good = store.add("gary", "https://push.example/1", "p", "a", "Pixel")
    status, out = post(app, {"notification": {"room_id": "!r", "counts": {"unread": 0},
                                              "devices": [{"app_id": "logos.web", "pushkey": good}]}})
    assert status == 200 and out == {"rejected": []} and app["sent"] == []


def test_a_private_alert_says_nothing_about_who_or_where():
    n = {"event_id": "$e", "room_id": "!g", "room_name": "Household Group", "sender_display_name": "Béla", "counts": {"unread": 3}}
    msg = push.message_for(n, private=True)
    assert msg["title"] == "Logos" and msg["body"] == "3 new messages" and msg["link"] == "#/chat/room/!g?event=%24e"
    assert "Béla" not in json.dumps(msg) and "Household" not in json.dumps(msg)


def test_notify_uses_each_persons_choice(app, monkeypatch):
    store = app["push_store"]
    g = store.add("gary", "https://push.example/1", "p", "a", "Pixel")
    b = store.add("bela", "https://push.example/2", "p", "a", "Pixel")
    monkeypatch.setattr(push, "alerts_private", lambda who: who == "bela")
    post(app, {"notification": {"event_id": "$e", "room_id": "!r", "sender_display_name": "Gary's agent", "counts": {"unread": 1},
                                "devices": [{"app_id": "logos.web", "pushkey": g}, {"app_id": "logos.web", "pushkey": b}]}})
    by = dict(app["sent"])
    assert by[g]["title"] == "Gary's agent" and by[b]["title"] == "Logos"


# ── one chat muted (1 Dec) ─────────────────────────────────────────────────────────────

def _muted_app(app, monkeypatch, mutes):
    store = app["push_store"]
    g = store.add("gary", "https://push.example/1", "p", "a", "Pixel")
    from gateway import notify_prefs
    monkeypatch.setattr(notify_prefs, "prefs_of_username", lambda who: {"chat_mutes": mutes} if who == "gary" else {})
    monkeypatch.setattr(push, "alerts_private", lambda who: False)
    monkeypatch.setattr(push, "person_names", lambda who: [who, "Gary"])
    monkeypatch.setattr(push, "MENTION_WAIT_S", 0.05)
    return g


def _note(event_id="$e", sender="@bela:x", room="!g", key="", tweaks=None):
    d = {"app_id": "logos.web", "pushkey": key}
    if tweaks:
        d["tweaks"] = tweaks
    return {"notification": {"event_id": event_id, "room_id": room, "sender": sender, "sender_display_name": "Béla",
                             "counts": {"unread": 1}, "devices": [d]}}


def post_all(app, steps):
    """Several notifications through one running app (an app runs on one event loop): each step is a body, or a
    function to call between them; returns how many were sent after each body."""
    async def run():
        counts = []
        async with TestClient(TestServer(app)) as client:
            for step in steps:
                if callable(step):
                    step()
                    continue
                await client.post(push.NOTIFY_PATH, json=step)
                counts.append(len(app["sent"]))
        return counts
    return asyncio.run(run())


def test_a_muted_chat_sends_nothing_and_others_still_do(app, monkeypatch):
    g = _muted_app(app, monkeypatch, {"!g": {"mode": "all", "until": 0}})
    assert post_all(app, [_note(key=g), _note(key=g, room="!other")]) == [0, 1]


def test_a_timed_mute_ends_by_itself(app, monkeypatch):
    import time as _t
    g = _muted_app(app, monkeypatch, {"!g": {"mode": "all", "until": _t.time() - 5}})
    post(app, _note(key=g))
    assert len(app["sent"]) == 1


def test_mentions_only_lets_through_a_highlight_a_named_agent_and_a_senders_note(app, monkeypatch):
    g = _muted_app(app, monkeypatch, {"!g": {"mode": "mentions", "until": 0}})
    from gateway import alert_text
    kept = alert_text.Kept()
    app["alert_text"] = kept
    counts = post_all(app, [
        _note(key=g),                                                 # a person's message, no mention: held back
        _note(key=g, tweaks={"highlight": True}),                     # the Matrix server saw a mention
        lambda: kept.put("$a", "household", "Gary, the bins go out tonight"),
        _note(event_id="$a", key=g, sender="@household-agent:x"),     # an agent's words name him
        lambda: kept.put("$b", "household", "The bins go out tonight"),
        _note(event_id="$b", key=g, sender="@household-agent:x"),     # ...and these do not
        lambda: app["push_mentions"].put("$c", "bela", "gary"),
        _note(event_id="$c", key=g),                                  # Béla's page: her message answers Gary
        lambda: app["push_mentions"].put("$d", "mallory", "gary"),
        _note(event_id="$d", key=g),                                  # a note from someone other than the sender
    ])
    assert counts == [0, 1, 2, 2, 3, 3]


def test_the_senders_note_is_kept_for_its_own_messages_only(app, monkeypatch):
    from gateway import dashboard_api
    monkeypatch.setattr(dashboard_api, "_user", lambda request: {"username": "bela"})

    async def run():
        async with TestClient(TestServer(app)) as client:
            headers = {"X-CSRF-Token": "t", "Cookie": "csrf_token=t"}
            r = await client.post("/api/v2/push/mentions", json={"event_id": "$x", "users": ["@gary:x", "@bela:x"]}, headers=headers)
            bad = await client.post("/api/v2/push/mentions", json={"event_id": "nope", "users": ["gary"]}, headers=headers)
            return r.status, await r.json(), bad.status
    status, out, bad = asyncio.run(run())
    assert status == 200 and out == {"kept": 1} and bad == 400
    assert app["push_mentions"].get("$x") == ("bela", "gary")


# ── private alerts: every kind, through the one choke point (send_to) ────────────────────────

def test_private_alerts_carry_no_user_text_for_any_kind(monkeypatch):
    """Settings › Notifications promises "no name or group on your lock screen": no kind may carry a title."""
    from pathlib import Path
    from gateway import notify_prefs
    secret = "Dentist with Sam at Hillcrest"
    sent = []

    class Store:
        def vapid_key(self):
            return None

        def devices(self, who):
            return [{"pushkey": "k"}]

        def get(self, key):
            return {"pushkey": key}

    async def fake_send(session, sub, message, key):
        sent.append(message)
        return 201
    monkeypatch.setattr(push, "send", fake_send)
    monkeypatch.setattr(push, "alerts_private", lambda who: True)
    monkeypatch.setattr(notify_prefs, "wants_push", lambda who, group: True)
    app = {"push_store": Store(), "push_session": object()}
    kinds = [g["id"] for g in notify_prefs.GROUPS] + ["widget:nas"]
    for kind in kinds:
        asyncio.run(push.send_to(app, "alex", kind, {"title": secret, "body": f"{secret} soon", "link": "#/noticeboard",
                                                     "room": "timer-1", "agent": secret, "name": secret}))
    assert len(sent) == len(kinds)
    for m in sent:
        assert secret not in json.dumps(m)
        assert m["title"] == "Logos" and m["body"] and m["link"] == "#/noticeboard" and m["room"] == "timer-1"
    assert {m["body"] for m in sent} >= {"A reminder", "A timer is done", "Something on the noticeboard", "New message"}
    # Not private: as the caller wrote it.
    sent.clear()
    monkeypatch.setattr(push, "alerts_private", lambda who: False)
    asyncio.run(push.send_to(app, "alex", "timers", {"title": secret, "body": "x"}))
    assert sent[0]["title"] == secret
    # A clear stays a clear.
    assert push.private_message("timers", {"clear": "timer-1"}) == {"clear": "timer-1"}
    # Nothing else sends a Web Push past send_to (handle_notify and the test push are in push.py and private already).
    root = Path(push.__file__).resolve().parent
    for f in root.rglob("*.py"):
        if f.name == "push.py":
            continue
        text = f.read_text(encoding="utf-8")
        assert "push.send(" not in text and "push_session" not in text, f"{f.name} sends past push.send_to"


def test_an_alert_says_which_conversation_it_is_in():
    # The Matrix server hands over the event's content with the push; a conversation's first-message id (m.relates_to) is
    # not encrypted, so it is read there: nothing is fetched and no token of anyone's is used (the app opens on it).
    base = {"event_id": "$e", "room_id": "!r", "sender": "@gary-agent:x", "counts": {"unread": 1}}
    thread = {"ciphertext": "x", "m.relates_to": {"rel_type": "m.thread", "event_id": "$root", "is_falling_back": True}}
    assert push.message_for({**base, "content": thread})["conv"] == "$root"
    assert push.message_for({**base, "content": thread}, True)["conv"] == "$root"                 # a private alert too: an id is not content
    assert push.message_for({**base, "content": {"ciphertext": "x"}})["conv"] == "main"
    assert push.message_for({**base, "content": {"ciphertext": "x", "m.relates_to": {"m.in_reply_to": {"event_id": "$q"}}}})["conv"] == "main"
    # Not told (no content in the push), or not an id: nothing, so the app does not guess.
    assert "conv" not in push.message_for(base)
    assert "conv" not in push.message_for({**base, "content": "x"})
    assert "conv" not in push.message_for({**base, "content": {"m.relates_to": {"rel_type": "m.thread", "event_id": 5}}})
    assert "conv" not in push.message_for({**base, "content": {"m.relates_to": {"rel_type": "m.thread", "event_id": "$" + "x" * 300}}})
    # Nothing else is added: no words, no sender beyond what the alert already had.
    out = push.message_for({**base, "content": thread, "sender_display_name": "Gary's agent"})
    assert set(out) == {"title", "body", "room", "link", "event", "unread", "conv"} and "$root" not in out["body"] + out["title"]
    assert "conv" not in push.message_for({**base, "event_id": ""})                               # a room read: only its count


def test_only_a_thread_or_no_relation_tells_the_conversation():
    base = {"event_id": "$e", "room_id": "!r", "sender": "@gary-agent:x", "counts": {"unread": 1}}
    # A reaction, an edit or another relation says nothing about which conversation the room's message is in.
    for rel in ({"rel_type": "m.annotation", "event_id": "$m", "key": "x"}, {"rel_type": "m.replace", "event_id": "$m"},
                {"rel_type": "m.reference", "event_id": "$m"}):
        assert push.conversation_of({"content": {"ciphertext": "x", "m.relates_to": rel}}) is None
        assert "conv" not in push.message_for({**base, "content": {"ciphertext": "x", "m.relates_to": rel}})
    # A plain reply, or no relation: Main.
    assert push.conversation_of({"content": {"m.relates_to": {"m.in_reply_to": {"event_id": "$q"}}}}) == "main"
    assert push.conversation_of({"content": {"ciphertext": "x"}}) == "main"
    assert push.conversation_of({}) is None
