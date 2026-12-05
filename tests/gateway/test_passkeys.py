"""Passkeys (fingerprint or face sign-in, gateway/auth/passkeys.py): adding one and signing in with it, against a
software authenticator (an EC key and the bytes a phone would send), and each thing that must be refused."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
import struct

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

pytest.importorskip("webauthn")          # installed with Logos (pyproject.toml); a checkout without it skips
import cbor2                             # noqa: E402  (comes with webauthn)
from cryptography.hazmat.primitives import hashes  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import ec  # noqa: E402

from gateway.auth import db as auth_db  # noqa: E402
from gateway.auth import passkeys as pk  # noqa: E402
from gateway.auth.handlers import handle_login, handle_logout, handle_me, handle_refresh  # noqa: E402
from gateway.auth.middleware import _rate_store, auth_middleware  # noqa: E402
from gateway.auth.password import hash_password  # noqa: E402

RP = "logos.example.org"
ORIGIN = "https://logos.example.org"
ENV = {pk.RP_ID_ENV: RP, pk.ORIGINS_ENV: ORIGIN}
PASSWORD = "correct horse battery"


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


class Phone:
    """A software authenticator: one passkey, as a phone's fingerprint reader would make and use it."""

    def __init__(self, rp=RP, origin=ORIGIN, verified=True):
        self.rp, self.origin, self.verified = rp, origin, verified
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.cred = os.urandom(32)
        self.count = 0
        self.user_handle = b""

    def _flags(self, attested=False) -> int:
        return 0x01 | (0x04 if self.verified else 0) | (0x40 if attested else 0)

    def _client(self, kind, challenge) -> bytes:
        return json.dumps({"type": kind, "challenge": challenge, "origin": self.origin, "crossOrigin": False}).encode()

    def make(self, options: dict) -> dict:
        """navigator.credentials.create(): the new passkey for these options."""
        self.user_handle = unb64(options["user"]["id"])
        nums = self.key.public_key().public_numbers()
        cose = cbor2.dumps({1: 2, 3: -7, -1: 1, -2: nums.x.to_bytes(32, "big"), -3: nums.y.to_bytes(32, "big")})
        auth = (hashlib.sha256(self.rp.encode()).digest() + bytes([self._flags(attested=True)]) + struct.pack(">I", self.count)
                + bytes(16) + struct.pack(">H", len(self.cred)) + self.cred + cose)
        return {"id": b64(self.cred), "rawId": b64(self.cred), "type": "public-key", "authenticatorAttachment": "platform",
                "clientExtensionResults": {},
                "response": {"clientDataJSON": b64(self._client("webauthn.create", options["challenge"])),
                             "attestationObject": b64(cbor2.dumps({"fmt": "none", "attStmt": {}, "authData": auth})),
                             "transports": ["internal"]}}

    def sign(self, options: dict, count=None) -> dict:
        """navigator.credentials.get(): this passkey's answer to a challenge."""
        self.count = self.count + 1 if count is None else count
        client = self._client("webauthn.get", options["challenge"])
        auth = hashlib.sha256(self.rp.encode()).digest() + bytes([self._flags()]) + struct.pack(">I", self.count)
        sig = self.key.sign(auth + hashlib.sha256(client).digest(), ec.ECDSA(hashes.SHA256()))
        return {"id": b64(self.cred), "rawId": b64(self.cred), "type": "public-key", "authenticatorAttachment": "platform",
                "clientExtensionResults": {},
                "response": {"clientDataJSON": b64(client), "authenticatorData": b64(auth), "signature": b64(sig),
                             "userHandle": b64(self.user_handle)}}


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(auth_db, "_DB_PATH", None)
    monkeypatch.setenv("LOGOS_JWT_SECRET", "test-secret-passkeys")
    monkeypatch.delenv("LOGOS_INTERNAL_TOKEN", raising=False)
    _rate_store.clear()
    auth_db.init_db(tmp_path)
    for name, role in (("gary", "admin"), ("bela", "user")):
        auth_db.create_user(email=f"{name}@example.org", username=name, password_hash=hash_password(PASSWORD), role=role,
                            display_name=name.title())
    return tmp_path


def _app(env=ENV) -> web.Application:
    app = web.Application(middlewares=[auth_middleware])
    app.router.add_post("/auth/login", handle_login)
    app.router.add_post("/auth/logout", handle_logout)
    app.router.add_post("/auth/refresh", handle_refresh)
    app.router.add_get("/auth/me", handle_me)
    pk.register(app, env)
    return app


class Browser:
    """One device's browser: its cookies, and the calls the pages make."""

    def __init__(self, app):
        self.app = app
        self.jar = aiohttp.CookieJar(unsafe=True)
        self.client = None

    async def __aenter__(self):
        self.client = TestClient(TestServer(self.app), cookie_jar=self.jar)
        await self.client.start_server()
        return self

    async def __aexit__(self, *a):
        await self.client.close()

    def cookie(self, name):
        return next((c.value for c in self.jar if c.key == name), "")

    @property
    def csrf(self):
        return {"X-CSRF-Token": self.cookie("csrf_token")}

    async def call(self, method, path, body=None, csrf=True):
        r = await self.client.request(method, path, json=body, headers=self.csrf if csrf else {})
        return r.status, (await r.json() if "json" in r.headers.get("Content-Type", "") else {})

    async def password(self, who="gary", password=PASSWORD):
        return await self.call("POST", "/auth/login", {"identifier": who, "password": password}, csrf=False)

    async def add(self, phone, name="My phone", password=None):
        st, begun = await self.call("POST", "/auth/passkeys/register/begin", {"password": password} if password else {})
        if st != 200:
            return st, begun
        return await self.call("POST", "/auth/passkeys/register/finish",
                               {"handle": begun["handle"], "credential": phone.make(begun["publicKey"]), "name": name})

    async def begin(self):
        st, begun = await self.call("POST", "/auth/passkeys/login/begin", csrf=False)
        assert st == 200, begun
        return begun

    async def finger(self, phone, **kw):
        begun = await self.begin()
        return await self.call("POST", "/auth/passkeys/login/finish",
                               {"handle": begun["handle"], "credential": phone.sign(begun["publicKey"], **kw)}, csrf=False)

    async def signed_in_as(self):
        st, me = await self.call("GET", "/auth/me")
        return me["user"]["username"] if st == 200 else None

    async def sign_out(self):
        await self.call("POST", "/auth/logout", csrf=False)
        self.jar.clear()


def run(coro):
    return asyncio.run(coro)


async def _with_passkey(app, who="gary", phone=None):
    """A browser signed out again after adding ``phone`` for ``who``."""
    phone = phone or Phone()
    b = Browser(app)
    await b.__aenter__()
    assert (await b.password(who))[0] == 200
    st, out = await b.add(phone)
    assert st == 200, out
    await b.sign_out()
    return b, phone


def _actions():
    return [r["action"] for r in auth_db.list_audit(limit=50)]


# ── the two happy paths ───────────────────────────────────────────────────────────────────────────────────────
def test_add_a_passkey_then_sign_in_with_it(home):
    async def go():
        app, phone = _app(), Phone()
        async with Browser(app) as b:
            assert (await b.call("GET", "/auth/passkeys/status"))[1] == {"enabled": True, "origins": [ORIGIN]}
            assert (await b.password())[0] == 200
            st, listed = await b.call("GET", "/auth/passkeys")
            assert listed["enabled"] and listed["passkeys"] == [] and listed["password_recent"] is True
            assert listed["origins"] == [ORIGIN]
            st, begun = await b.call("POST", "/auth/passkeys/register/begin", {})
            opts = begun["publicKey"]
            assert st == 200 and opts["rp"] == {"name": "Logos", "id": RP} and opts["attestation"] == "none"
            sel = opts["authenticatorSelection"]
            assert sel["userVerification"] == "required" and sel["residentKey"] == "required"
            assert sel["authenticatorAttachment"] == "platform" and opts["user"]["name"] == "gary"
            st, out = await b.call("POST", "/auth/passkeys/register/finish",
                                   {"handle": begun["handle"], "credential": phone.make(opts), "name": "  Gary's   Pixel "})
            assert st == 200 and out["passkey"]["name"] == "Gary's Pixel" and out["passkey"]["last_used_at"] is None
            assert "public_key" not in json.dumps(out) and "credential_id" not in json.dumps(out)
            await b.sign_out()
            assert await b.signed_in_as() is None

            begun = await b.begin()
            assert begun["publicKey"]["userVerification"] == "required" and begun["publicKey"]["rpId"] == RP
            assert not begun["publicKey"].get("allowCredentials")              # no username asked: the passkey says who
            st, out = await b.call("POST", "/auth/passkeys/login/finish",
                                   {"handle": begun["handle"], "credential": phone.sign(begun["publicKey"])}, csrf=False)
            assert st == 200 and out["user"]["username"] == "gary" and "setup_required" in out
            assert await b.signed_in_as() == "gary"                            # the same session a password starts
            assert b.cookie("access_token") and b.cookie("csrf_token")
            assert (await b.client.post("/auth/refresh")).status == 200        # and it refreshes like one
            st, listed = await b.call("GET", "/auth/passkeys")
            assert listed["passkeys"][0]["last_used_at"] and listed["password_recent"] is False
        assert _actions().count("passkey_added") == 1 and "login" in _actions()
    run(go())


def test_a_second_person_gets_their_own(home):
    async def go():
        app = _app()
        g, gphone = await _with_passkey(app, "gary")
        b, bphone = await _with_passkey(app, "bela")
        assert (await g.finger(gphone))[1]["user"]["username"] == "gary"
        assert (await b.finger(bphone))[1]["user"]["username"] == "bela"
        assert (await b.call("GET", "/auth/passkeys"))[1]["passkeys"][0]["name"] == "My phone"
        assert len((await b.call("GET", "/auth/passkeys"))[1]["passkeys"]) == 1
        await g.__aexit__(); await b.__aexit__()
    run(go())


def test_a_passkey_sign_in_leaves_other_devices_signed_in(home):
    async def go():
        app = _app()
        b, phone = await _with_passkey(app)
        async with Browser(app) as other:
            assert (await other.password())[0] == 200
            assert (await b.finger(phone))[0] == 200
            assert await other.signed_in_as() == "gary"
        await b.__aexit__()
    run(go())


# ── what is refused ───────────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("phone_kw, why", [
    ({"origin": "https://logos.example.com"}, "wrong origin"),
    ({"origin": "https://evil.logos.example.org.example.net"}, "an origin that only looks like it"),
    ({"rp": "other.example.org"}, "wrong relying party"),
    ({"verified": False}, "no fingerprint, only a touch"),
])
def test_adding_is_refused(home, phone_kw, why):
    async def go():
        async with Browser(_app()) as b:
            await b.password()
            st, out = await b.add(Phone(**phone_kw))
            assert st == 400 and out["error"] == "passkey_refused", why
            assert (await b.call("GET", "/auth/passkeys"))[1]["passkeys"] == []
        assert "passkey_refused" in _actions() and "passkey_added" not in _actions()
    run(go())


@pytest.mark.parametrize("change, why", [
    ({"origin": "https://logos.example.com"}, "wrong origin"),
    ({"rp": "other.example.org"}, "wrong relying party"),
    ({"verified": False}, "no fingerprint, only a touch"),
])
def test_signing_in_is_refused(home, change, why):
    async def go():
        b, phone = await _with_passkey(_app())
        for k, v in change.items():
            setattr(phone, k, v)
        st, out = await b.finger(phone)
        assert st == 401 and out["error"] == "passkey_refused", why
        assert await b.signed_in_as() is None and not b.cookie("access_token")
        await b.__aexit__()
        assert "passkey_refused" in _actions()
    run(go())


def test_a_wrong_signature_is_refused(home):
    async def go():
        b, phone = await _with_passkey(_app())
        phone.key = ec.generate_private_key(ec.SECP256R1())               # another device claiming the same passkey
        assert (await b.finger(phone))[0] == 401
        await b.__aexit__()
    run(go())


def test_a_challenge_works_once(home):
    async def go():
        b, phone = await _with_passkey(_app())
        begun = await b.begin()
        answer = {"handle": begun["handle"], "credential": phone.sign(begun["publicKey"])}
        assert (await b.call("POST", "/auth/passkeys/login/finish", answer, csrf=False))[0] == 200
        await b.sign_out()
        st, out = await b.call("POST", "/auth/passkeys/login/finish", answer, csrf=False)      # replayed
        assert st == 400 and out["error"] == "challenge_unusable" and await b.signed_in_as() is None
        # A refused try uses its challenge up too.
        begun = await b.begin()
        phone.origin = "https://logos.example.com"
        bad = {"handle": begun["handle"], "credential": phone.sign(begun["publicKey"])}
        assert (await b.call("POST", "/auth/passkeys/login/finish", bad, csrf=False))[0] == 401
        phone.origin = ORIGIN
        good = {"handle": begun["handle"], "credential": phone.sign(begun["publicKey"])}
        assert (await b.call("POST", "/auth/passkeys/login/finish", good, csrf=False))[0] == 400
        # An answer to a challenge Logos never gave.
        made_up = {"handle": "nope", "credential": phone.sign({"challenge": b64(os.urandom(32))})}
        assert (await b.call("POST", "/auth/passkeys/login/finish", made_up, csrf=False))[0] == 400
        await b.__aexit__()
    run(go())


def test_a_challenge_runs_out(home):
    async def go():
        app = _app()
        now = [1000.0]
        app[pk.APP_KEY].challenges.clock = lambda: now[0]
        b, phone = await _with_passkey(app)
        begun = await b.begin()
        now[0] += pk.CHALLENGE_TTL + 1
        st, out = await b.call("POST", "/auth/passkeys/login/finish",
                               {"handle": begun["handle"], "credential": phone.sign(begun["publicKey"])}, csrf=False)
        assert st == 400 and out["error"] == "challenge_unusable"
        assert (await b.finger(phone))[0] == 200                           # a fresh one works
        await b.__aexit__()
    run(go())


def test_a_counter_going_backwards_is_refused(home):
    async def go():
        b, phone = await _with_passkey(_app())
        assert (await b.finger(phone, count=5))[0] == 200
        await b.sign_out()
        st, out = await b.finger(phone, count=3)                           # a copy of the passkey, behind the real one
        assert st == 401 and out["error"] == "passkey_refused"
        assert (await b.finger(phone, count=5))[0] == 401                  # the same number again too
        assert (await b.finger(phone, count=6))[0] == 200
        await b.__aexit__()
    run(go())


def test_someone_removed_cannot_sign_in_and_can_again_when_restored(home):
    async def go():
        b, phone = await _with_passkey(_app(), "bela")
        bela = auth_db.get_user_by_username("bela")
        auth_db.update_user(bela["id"], status="suspended")
        auth_db.end_sessions(bela["id"])
        st, out = await b.finger(phone)
        assert st == 401 and out["error"] == "passkey_unknown" and await b.signed_in_as() is None
        auth_db.update_user(bela["id"], status="active")                   # restored within the 30 days
        assert (await b.finger(phone))[0] == 200 and await b.signed_in_as() == "bela"
        # Every session ended (a new password, a reset): the passkey's session ends like any other.
        auth_db.end_sessions(bela["id"])
        assert await b.signed_in_as() is None
        await b.__aexit__()
    run(go())


def test_deleting_the_account_deletes_its_passkeys(home):
    async def go():
        b, phone = await _with_passkey(_app(), "bela")
        bela = auth_db.get_user_by_username("bela")
        auth_db.delete_user(bela["id"])
        assert auth_db.list_passkeys(bela["id"]) == [] and (await b.finger(phone))[0] == 401
        await b.__aexit__()
    run(go())


def test_a_removed_passkey_stops_at_the_next_try(home):
    async def go():
        app = _app()
        b, phone = await _with_passkey(app)
        assert (await b.finger(phone))[0] == 200
        pid = (await b.call("GET", "/auth/passkeys"))[1]["passkeys"][0]["id"]
        assert (await b.call("PATCH", f"/auth/passkeys/{pid}", {"name": "Old phone"}))[1]["passkey"]["name"] == "Old phone"
        assert (await b.call("PATCH", f"/auth/passkeys/{pid}", {"name": "  "}))[0] == 400
        assert (await b.call("DELETE", f"/auth/passkeys/{pid}", csrf=False))[0] == 403           # CSRF
        st, out = await b.call("DELETE", f"/auth/passkeys/{pid}")
        assert st == 200 and out == {"ok": True, "left": 0}                # the last one may go: the password stays
        assert (await b.call("DELETE", f"/auth/passkeys/{pid}"))[0] == 404
        await b.sign_out()
        st, out = await b.finger(phone)
        assert st == 401 and out["error"] == "passkey_unknown"
        assert (await b.password())[0] == 200
        await b.__aexit__()
        assert "passkey_removed" in _actions()
    run(go())


def test_nobody_touches_another_persons_passkeys(home):
    async def go():
        app = _app()
        g, gphone = await _with_passkey(app, "gary")
        assert (await g.finger(gphone))[0] == 200
        pid = (await g.call("GET", "/auth/passkeys"))[1]["passkeys"][0]["id"]
        async with Browser(app) as b:
            await b.password("bela")
            assert (await b.call("GET", "/auth/passkeys"))[1]["passkeys"] == []
            assert (await b.call("DELETE", f"/auth/passkeys/{pid}"))[0] == 404
            assert (await b.call("PATCH", f"/auth/passkeys/{pid}", {"name": "mine now"}))[0] == 404
            # Gary's challenge, answered in Béla's session.
            st, begun = await g.call("POST", "/auth/passkeys/register/begin", {"password": PASSWORD})
            st, out = await b.call("POST", "/auth/passkeys/register/finish",
                                   {"handle": begun["handle"], "credential": Phone().make(begun["publicKey"])})
            assert st == 400 and out["error"] == "challenge_unusable"
            # The same device added twice, by anyone.
            st, out = await b.add(gphone)
            assert st == 409 and out["error"] == "already_added"
        await g.__aexit__()
    run(go())


def test_sign_in_tries_are_rate_limited(home):
    async def go():
        b, phone = await _with_passkey(_app())
        _rate_store.clear()
        codes = [(await b.call("POST", "/auth/passkeys/login/begin", csrf=False))[0] for _ in range(31)]
        assert codes[:30] == [200] * 30 and codes[30] == 429
        assert (await b.call("POST", "/auth/passkeys/login/finish", {"handle": "x", "credential": {}}, csrf=False))[0] == 429
        await b.__aexit__()
    run(go())


# ── adding needs the password, typed a moment ago ─────────────────────────────────────────────────────────────
def test_adding_needs_the_password_typed_lately(home):
    async def go():
        app = _app()
        now = [5000.0]
        app[pk.APP_KEY].recent.clock = lambda: now[0]
        async with Browser(app) as b:
            assert (await b.call("POST", "/auth/passkeys/register/begin", {}))[0] in (401, 403)       # not signed in
            await b.password()
            assert (await b.call("POST", "/auth/passkeys/register/begin", {}, csrf=False))[0] == 403  # CSRF
            now[0] += pk.RECENT_TTL + 1                                     # signed in a while ago
            st, out = await b.call("POST", "/auth/passkeys/register/begin", {})
            assert st == 403 and out["error"] == "password_needed"
            st, out = await b.call("POST", "/auth/passkeys/register/begin", {"password": "not my password"})
            assert st == 403 and out["error"] == "invalid_password"
            st, out = await b.call("POST", "/auth/passkeys/password", {"password": "not my password"})
            assert st == 403 and out["error"] == "invalid_password"
            assert (await b.call("POST", "/auth/passkeys/password", {"password": PASSWORD}))[0] == 200
            assert (await b.call("GET", "/auth/passkeys"))[1]["password_recent"] is True
            # Begun in time, finished too late: not kept.
            phone = Phone()
            st, begun = await b.call("POST", "/auth/passkeys/register/begin", {})
            now[0] += pk.RECENT_TTL + 1
            st, out = await b.call("POST", "/auth/passkeys/register/finish",
                                   {"handle": begun["handle"], "credential": phone.make(begun["publicKey"])})
            assert st == 403 and out["error"] == "password_needed"
            # With the password in the request itself.
            assert (await b.add(Phone(), password=PASSWORD))[0] == 200
        # Another session of the same person did not type it.
        async with Browser(app) as b2:
            await b2.password()
            now[0] += pk.RECENT_TTL + 1
            async with Browser(app) as b3:
                await b3.password()                                        # b3 typed it just now; b2 did not
                assert (await b2.call("POST", "/auth/passkeys/register/begin", {}))[1]["error"] == "password_needed"
                assert (await b3.call("POST", "/auth/passkeys/register/begin", {}))[0] == 200
        assert "passkey_password_failed" in _actions()
    run(go())


def test_a_signed_in_session_by_passkey_must_type_the_password_to_add_another(home):
    async def go():
        b, phone = await _with_passkey(_app())
        assert (await b.finger(phone))[0] == 200
        assert (await b.add(Phone()))[1]["error"] == "password_needed"
        assert (await b.add(Phone(), password=PASSWORD))[0] == 200
        await b.__aexit__()
    run(go())


def test_at_most_ten(home, monkeypatch):
    monkeypatch.setattr(pk, "MAX_PASSKEYS", 2)

    async def go():
        async with Browser(_app()) as b:
            await b.password()
            assert (await b.add(Phone()))[0] == 200 and (await b.add(Phone()))[0] == 200
            st, out = await b.add(Phone())
            assert st == 409 and out["error"] == "too_many"
    run(go())


# ── configuration ─────────────────────────────────────────────────────────────────────────────────────────────
def test_unset_logos_is_as_before(home, caplog):
    async def go():
        async with Browser(_app(env={})) as b:
            assert (await b.call("GET", "/auth/passkeys/status"))[1] == {"enabled": False, "origins": []}
            assert (await b.call("POST", "/auth/passkeys/login/begin", csrf=False))[0] == 404
            assert (await b.call("POST", "/auth/passkeys/login/finish", {}, csrf=False))[0] == 404
            assert (await b.password())[0] == 200 and await b.signed_in_as() == "gary"
            st, listed = await b.call("GET", "/auth/passkeys")
            assert listed["enabled"] is False and listed["passkeys"] == [] and listed["password_recent"] is False
            assert (await b.call("POST", "/auth/passkeys/register/begin", {"password": PASSWORD}))[0] == 404
            assert (await b.call("POST", "/auth/passkeys/password", {"password": PASSWORD}))[0] == 404
    run(go())


@pytest.mark.parametrize("env, ok, origins", [
    ({}, False, ()),
    ({pk.RP_ID_ENV: "logos.example.org", pk.ORIGINS_ENV: "https://logos.example.org"}, True, ("https://logos.example.org",)),
    ({pk.RP_ID_ENV: "Example.org.", pk.ORIGINS_ENV: " https://logos.example.org/ , https://calendar.example.org:443,https://logos.example.org"},
     True, ("https://logos.example.org", "https://calendar.example.org")),
    ({pk.RP_ID_ENV: "example.org", pk.ORIGINS_ENV: "https://logos.example.org:8443"}, True, ("https://logos.example.org:8443",)),
    ({pk.RP_ID_ENV: "localhost", pk.ORIGINS_ENV: "http://localhost:8779"}, True, ("http://localhost:8779",)),
    ({pk.RP_ID_ENV: "logos.example.org"}, False, ()),
    ({pk.ORIGINS_ENV: "https://logos.example.org"}, False, ()),
    ({pk.RP_ID_ENV: "logos.example.org", pk.ORIGINS_ENV: "http://logos.example.org"}, False, ()),                # not https
    ({pk.RP_ID_ENV: "logos.example.org", pk.ORIGINS_ENV: "https://logos.example.org,http://logos.example.org"}, False, ()),
    ({pk.RP_ID_ENV: "logos.example.org", pk.ORIGINS_ENV: "https://example.org"}, False, ()),                     # above the name
    ({pk.RP_ID_ENV: "example.org", pk.ORIGINS_ENV: "https://notexample.org"}, False, ()),
    ({pk.RP_ID_ENV: "example.org", pk.ORIGINS_ENV: "https://example.org.example.net"}, False, ()),
    ({pk.RP_ID_ENV: "example.org", pk.ORIGINS_ENV: "https://logos.example.org/app"}, False, ()),                 # a path
    ({pk.RP_ID_ENV: "example.org", pk.ORIGINS_ENV: "https://user@logos.example.org"}, False, ()),
    ({pk.RP_ID_ENV: "https://example.org", pk.ORIGINS_ENV: "https://example.org"}, False, ()),                   # a link, not a name
    ({pk.RP_ID_ENV: "192.0.2.10", pk.ORIGINS_ENV: "https://192.0.2.10"}, False, ()),                             # an address
    ({pk.RP_ID_ENV: "example.org", pk.ORIGINS_ENV: "http://localhost:8779"}, False, ()),
    ({pk.RP_ID_ENV: "example.org", pk.ORIGINS_ENV: " , "}, False, ()),
])
def test_configuration(env, ok, origins):
    config, why = pk.load(env)
    assert (config is not None) == ok, why
    if ok:
        assert config.origins == origins and why == ""
    else:
        assert bool(why) == bool(env)                 # nothing set: nothing to complain about


def test_a_wrong_configuration_says_so_and_switches_passkeys_off(home, caplog):
    caplog.set_level("INFO")
    app = _app(env={pk.RP_ID_ENV: "logos.example.org", pk.ORIGINS_ENV: "http://logos.example.org"})
    assert not pk.enabled(app) and "passkeys: OFF, the password still works" in caplog.text and "must be https" in caplog.text
    caplog.clear()
    assert pk.enabled(_app()) and "passkeys: on for logos.example.org" in caplog.text


def test_without_the_library_passkeys_are_off():
    def missing():
        raise ImportError("no webauthn")
    config, why = pk.load(ENV, lib=missing)
    assert config is None and "webauthn library is not available" in why


def test_the_configuration_is_never_the_requests_host(home):
    """A request that claims another Host changes nothing: the name and the addresses are the configured ones."""
    async def go():
        b, phone = await _with_passkey(_app())
        r = await b.client.post("/auth/passkeys/login/begin", headers={"Host": "evil.example.net"})
        begun = await r.json()
        assert begun["publicKey"]["rpId"] == RP
        phone.origin = "https://evil.example.net"
        r = await b.client.post("/auth/passkeys/login/finish", headers={"Host": "evil.example.net"},
                                json={"handle": begun["handle"], "credential": phone.sign(begun["publicKey"])})
        assert r.status == 401
        await b.__aexit__()
    run(go())


def test_one_passkey_works_on_every_configured_address(home):
    async def go():
        env = {pk.RP_ID_ENV: "example.org", pk.ORIGINS_ENV: "https://logos.example.org,https://calendar.example.org"}
        phone = Phone(rp="example.org", origin="https://logos.example.org")
        b, phone = await _with_passkey(_app(env), phone=phone)
        phone.origin = "https://calendar.example.org"
        assert (await b.finger(phone))[0] == 200
        await b.sign_out()
        phone.origin = "https://other.example.org"                          # under the name, but not one of the addresses
        assert (await b.finger(phone))[0] == 401
        await b.__aexit__()
    run(go())


# ── small things ──────────────────────────────────────────────────────────────────────────────────────────────
def test_names():
    assert pk.clean_name("  Gary's\n Pixel  ") == "Gary's Pixel" and pk.clean_name("", "Android phone") == "Android phone"
    assert len(pk.clean_name("x" * 200)) == pk.NAME_MAX
    assert pk.device_word("Mozilla/5.0 (Linux; Android 16; Pixel 9) Chrome/140 Mobile") == "Android phone"
    assert pk.device_word("Mozilla/5.0 (iPhone; CPU iPhone OS 19_0 like Mac OS X)") == "iPhone"
    assert pk.device_word(None) == "This device"


def test_challenges_are_capped():
    c = pk.Challenges(cap=3)
    handles = [c.new("login", b"x") for _ in range(5)]
    assert c.take(handles[0], "login") is None and c.take(handles[4], "login") is not None
    h = c.new("login", b"y")
    assert c.take(h, "register") is None and c.take(h, "login") is None       # the wrong kind uses it up too


def test_an_admin_password_reset_keeps_passkeys_and_is_logged(home):
    """People › Reset password (gateway/people_api.py handle_password_reset) notes how many passkeys stay."""
    import inspect
    from gateway import people_api
    src = inspect.getsource(people_api.handle_password_reset)
    assert "passkeys_kept=auth_db.count_passkeys" in src and "remove_passkey" not in src

    async def go():
        b, phone = await _with_passkey(_app(), "bela")
        bela = auth_db.get_user_by_username("bela")
        auth_db.update_user(bela["id"], password_hash=hash_password("a password nobody knows"))    # what the reset does
        auth_db.end_sessions(bela["id"])
        assert auth_db.count_passkeys(bela["id"]) == 1 and (await b.finger(phone))[0] == 200
        await b.__aexit__()
    run(go())
