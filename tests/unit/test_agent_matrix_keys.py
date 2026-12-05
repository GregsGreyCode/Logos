"""An agent's Matrix recovery key and identity, rotated from the host (gateway/matrix_ssss.py,
``scripts/logos-rotate <agent> recovery|reset-identity``), against a fake homeserver with real crypto."""

from __future__ import annotations

import importlib.util
import json
import os
import stat
import urllib.parse
from importlib.machinery import SourceFileLoader
from pathlib import Path

import pytest

from gateway import agent_identity as ai
from gateway import matrix_ssss as m
from gateway import secret_rotation as rot

REPO = Path(__file__).resolve().parents[2]
UID, DEVICE, PASSWORD = "@home-agent:example.test", "AGENTDEV", "pw-not-real"


class FakeServer:
    """Account data, cross-signing keys and one device, as a homeserver keeps them; device_signing/upload asks for
    the password (user-interactive auth) as real servers do."""

    def __init__(self):
        self.data = {}
        self.master = None
        self.self_signing = None
        self.device = {"user_id": UID, "device_id": DEVICE, "algorithms": ["m.olm.v1.curve25519-aes-sha2"],
                       "keys": {f"ed25519:{DEVICE}": "devkey", f"curve25519:{DEVICE}": "devcurve"},
                       "signatures": {UID: {f"ed25519:{DEVICE}": "selfsig"}}}
        self.writes = []
        self.uploads = []
        self.refuse_upload = False

    def call(self, method, path, body):
        if path.endswith("/account/whoami"):
            return {"user_id": UID}
        if "/account_data/" in path:
            kind = urllib.parse.unquote(path.rsplit("/", 1)[1])
            if method == "PUT":
                self.writes.append(kind)
                self.data[kind] = json.loads(json.dumps(body))
                return {}
            return json.loads(json.dumps(self.data[kind])) if kind in self.data else {"errcode": "M_NOT_FOUND"}
        if path.endswith("/keys/query"):
            out = {"device_keys": {UID: {DEVICE: json.loads(json.dumps(self.device))}}}
            if self.master:
                out["master_keys"] = {UID: self.master}
            return out
        if path.endswith("/keys/device_signing/upload"):
            if (body.get("auth") or {}).get("password") != PASSWORD:
                return {"session": "s1", "flows": [{"stages": ["m.login.password"]}]}
            if self.refuse_upload:
                return {"errcode": "M_FORBIDDEN"}
            self.uploads.append(body)
            self.master, self.self_signing = body["master_key"], body["self_signing_key"]
            return {}
        if path.endswith("/keys/signatures/upload"):
            self.device = body[UID][DEVICE]
            return {"failures": {}}
        raise AssertionError(path)


def _setup(server, seeds=None, backup="backup-key-b64"):
    """An agent as hermes leaves it: cross-signing keys published, stored under a recovery key."""
    seeds = seeds or m.new_seeds()
    server.master = m.cross_signing_keys(UID, seeds)["master_key"]
    kid, raw, meta = m.new_key()
    server.data[f"m.secret_storage.key.{kid}"] = meta
    server.data[m.DEFAULT_KEY] = {"key": kid}
    plain = {n: m.b64(s) for n, s in seeds.items()}
    if backup:
        plain[m.BACKUP] = backup
    for n, v in plain.items():
        server.data[n] = {"encrypted": {kid: m.encrypt(raw, n, v)}}
    server.writes.clear()
    return m.encode_recovery_key(raw), plain


def _acct(server):
    return m.Account(UID, server.call)


# ── the formats ───────────────────────────────────────────────────────────────────────────────

def test_recovery_key_round_trip_and_checks():
    raw = os.urandom(32)
    text = m.encode_recovery_key(raw)
    assert text.startswith("Es") and all(len(p) == 4 for p in text.split(" ")[:-1])
    assert m.decode_recovery_key(text) == raw and m.decode_recovery_key(text.replace(" ", "")) == raw
    broken = text[:-1] + ("a" if text[-1] != "a" else "b")
    assert m.decode_recovery_key(broken) is None
    assert m.decode_recovery_key("not a key 0OIl") is None


def test_secrets_encrypt_and_the_key_description_checks():
    kid, raw, meta = m.new_key()
    assert m.key_fits(meta, raw) and not m.key_fits(meta, os.urandom(32))
    enc = m.encrypt(raw, m.MASTER, "c2VjcmV0")
    assert m.decrypt(raw, m.MASTER, enc) == "c2VjcmV0"
    with pytest.raises(m.SSSSError):
        m.decrypt(raw, m.SELF_SIGNING, enc)          # the name is part of the key
    with pytest.raises(m.SSSSError):
        m.decrypt(os.urandom(32), m.MASTER, enc)


def test_cross_signing_keys_are_signed_by_the_master_key():
    seeds = m.new_seeds()
    keys = m.cross_signing_keys(UID, seeds)
    master = m.public_of(seeds[m.MASTER])
    assert keys["master_key"]["keys"] == {f"ed25519:{master}": master}
    assert m.verify_json(keys["self_signing_key"], master, UID) and m.verify_json(keys["user_signing_key"], master, UID)
    assert not m.verify_json(keys["self_signing_key"], m.public_of(seeds[m.SELF_SIGNING]), UID)


# ── R1: a new recovery key, the same identity ─────────────────────────────────────────────────

def test_rekey_keeps_the_identity_and_retires_the_old_key():
    server = FakeServer()
    old, plain = _setup(server)
    master_before = json.dumps(server.master, sort_keys=True)
    steps = []
    names = m.rekey(_acct(server), old, pending=lambda k: steps.append(("pending", k)),
                    commit=lambda k: steps.append(("commit", k)), say=steps.append)
    assert names == sorted(plain)
    (p, new), (c, new2) = [s for s in steps if isinstance(s, tuple)]
    assert (p, c) == ("pending", "commit") and new == new2 and new != old
    # the identity is untouched: no upload, same master key
    assert json.dumps(server.master, sort_keys=True) == master_before and not server.uploads
    # the new key opens everything as before; the old one opens nothing
    _id, _raw, now = m.open_storage(_acct(server), new)
    assert now == plain
    with pytest.raises(m.SSSSError):
        m.open_storage(_acct(server), old)
    for n in plain:
        assert list(server.data[n]["encrypted"]) == [server.data[m.DEFAULT_KEY]["key"]]
    assert not any(new in str(s) or old in str(s) for s in steps if isinstance(s, str))   # nothing said holds a key


def test_rekey_dry_run_writes_nothing():
    server = FakeServer()
    old, _plain = _setup(server)
    said = []
    m.rekey(_acct(server), old, pending=lambda k: pytest.fail("saved"), commit=lambda k: pytest.fail("saved"),
            dry_run=True, say=said.append)
    assert server.writes == [] and said


def test_rekey_refuses_a_wrong_key_or_a_stale_identity():
    server = FakeServer()
    _old, _plain = _setup(server)
    with pytest.raises(m.SSSSError, match="does not fit"):
        m.rekey(_acct(server), m.encode_recovery_key(os.urandom(32)), pending=print, commit=print)
    with pytest.raises(m.SSSSError, match="not a recovery key"):
        m.rekey(_acct(server), "nonsense", pending=print, commit=print)
    server2 = FakeServer()
    old2, _ = _setup(server2)
    server2.master = m.cross_signing_keys(UID, m.new_seeds())["master_key"]      # someone else's identity now
    with pytest.raises(m.SSSSError, match="not the one the server has"):
        m.rekey(_acct(server2), old2, pending=print, commit=print)
    assert server.writes == [] and server2.writes == []


def test_a_rekey_stopped_before_commit_leaves_the_old_key_working():
    server = FakeServer()
    old, plain = _setup(server)

    def boom(_k):
        raise RuntimeError("power cut")
    with pytest.raises(RuntimeError):
        m.rekey(_acct(server), old, pending=lambda k: None, commit=boom, say=lambda s: None)
    # stored under both keys, the old one still opens (the new one is the default; the old description stays)
    old_raw = m.decode_recovery_key(old)
    for n, v in plain.items():
        encs = server.data[n]["encrypted"]
        assert len(encs) == 2 and any(m.decrypt(old_raw, n, e) == v for kid, e in encs.items()
                                      if m.key_fits(server.data[f"m.secret_storage.key.{kid}"], old_raw))


# ── R2: a new identity ─────────────────────────────────────────────────────────────────────────

def test_reset_identity_new_keys_signed_device_kept_backup_and_recorded_first():
    server = FakeServer()
    old, plain = _setup(server)
    old_master = server.master
    order = []
    saved = {}
    master = m.reset_identity(
        _acct(server), PASSWORD, DEVICE, old, say=lambda s: None,
        pending=lambda k: saved.setdefault("pending", k), commit=lambda k: saved.setdefault("commit", k),
        record=lambda mk: order.append(("record", mk, bool(server.uploads))),
        unrecord=lambda mk: pytest.fail("unrecorded"))
    assert order == [("record", master, False)]                    # recorded before the server had the keys
    assert server.master != old_master and list(server.master["keys"].values()) == [master]
    ssk = list(server.self_signing["keys"].values())[0]
    assert m.verify_json(server.device, ssk, UID)                 # the agent's device signed by its new identity
    assert server.device["signatures"][UID][f"ed25519:{DEVICE}"] == "selfsig"
    new = saved["commit"]
    _id, _raw, now = m.open_storage(_acct(server), new)
    assert now[m.BACKUP] == plain[m.BACKUP]                       # the message backup key kept
    assert m.public_of(m.unb64(now[m.MASTER])) == master
    with pytest.raises(m.SSSSError):
        m.open_storage(_acct(server), old)
    # the new private keys were never written under the old (perhaps leaked) key
    for n in m.CROSS_SIGNING:
        assert len(server.data[n]["encrypted"]) == 1


def test_reset_identity_refused_by_the_server_takes_its_record_back():
    server = FakeServer()
    old, _plain = _setup(server)
    server.refuse_upload = True
    back = []
    with pytest.raises(m.SSSSError, match="M_FORBIDDEN"):
        m.reset_identity(_acct(server), PASSWORD, DEVICE, old, say=lambda s: None, pending=print, commit=print,
                         record=lambda mk: back.append(("record", mk)), unrecord=lambda mk: back.append(("unrecord", mk)))
    assert [b[0] for b in back] == ["record", "unrecord"] and back[0][1] == back[1][1]


def test_reset_identity_dry_run_and_a_lost_recovery_key():
    server = FakeServer()
    _setup(server)
    m.reset_identity(_acct(server), PASSWORD, DEVICE, "", dry_run=True, say=lambda s: None, pending=print,
                     commit=print, record=lambda mk: pytest.fail("recorded"), unrecord=print)
    assert server.writes == [] and not server.uploads
    # the old recovery key lost: a new storage all the same
    saved = {}
    master = m.reset_identity(_acct(server), PASSWORD, DEVICE, m.encode_recovery_key(os.urandom(32)),
                              say=lambda s: None, pending=lambda k: None, commit=lambda k: saved.setdefault("k", k),
                              record=lambda mk: None, unrecord=print)
    assert master and m.open_storage(_acct(server), saved["k"])[2].keys() >= set(m.CROSS_SIGNING)


# ── the Rotator and the script ────────────────────────────────────────────────────────────────

class FakeRT:
    def __init__(self, tmp, recovery):
        self.env = {"LOGOS_HOME": str(tmp / "logos"), "XDG_CONFIG_HOME": str(tmp / "conf"), "HOME": str(tmp)}
        self.files = {("logos-home-home", "matrix-recovery-key"): recovery + "\n",
                      ("logos-home-home", ".env"): f"MATRIX_DEVICE_ID={DEVICE}\nMATRIX_RECOVERY_KEY={recovery}\n"}
        self.puts, self.runs, self.ups = [], [], []

    def defined(self):
        return ["home"]

    def get(self, vol, rel):
        return self.files.get((vol, rel), "")

    def put(self, vol, rel, content, mode="0640"):
        self.puts.append((rel, mode))
        self.files[(vol, rel)] = content

    def run(self, argv, *, input=None, check=True):
        self.runs.append(list(argv))
        if argv[-1].startswith("/v/"):
            self.files.pop(("logos-home-home", argv[-1][3:]), None)
        return ""

    def up(self, name, load_model=True):
        self.ups.append(name)
        return 0


def _rotator(tmp_path, monkeypatch, busy=False):
    server = FakeServer()
    old, plain = _setup(server)
    r = FakeRT(tmp_path, old)
    said = []
    ro = rot.Rotator(r, say=said.append, busy=lambda n: busy)
    monkeypatch.setattr(ro, "_matrix_account", lambda name: (_acct(server), UID, PASSWORD, DEVICE))
    return ro, r, server, old, plain, said


def test_rotator_recovery_puts_the_new_key_where_the_old_one_was(tmp_path, monkeypatch):
    ro, r, server, old, plain, said = _rotator(tmp_path, monkeypatch)
    ro.rotate_recovery("home")
    new = r.files[("logos-home-home", "matrix-recovery-key")].strip()
    assert new != old and m.open_storage(_acct(server), new)[2] == plain
    assert f"MATRIX_RECOVERY_KEY={new}" in r.files[("logos-home-home", ".env")]
    assert ("matrix-recovery-key", "0600") in r.puts and (".env", "0600") in r.puts
    assert ("logos-home-home", "matrix-recovery-key.new") not in r.files      # the pending copy is gone
    assert r.ups == []                                                       # no restart
    assert not any(new in s or old in s for s in said)


def test_rotator_dry_runs_change_nothing(tmp_path, monkeypatch):
    ro, r, server, old, _plain, said = _rotator(tmp_path, monkeypatch)
    ro.rotate_recovery("home", dry_run=True)
    ro.reset_identity("home", dry_run=True)
    assert r.puts == [] and server.writes == [] and r.ups == [] and not server.uploads
    assert ai.load(r.env) == []
    assert any("dry run" in s for s in said)


def test_rotator_reset_identity_records_rotates_the_token_and_recreates(tmp_path, monkeypatch):
    ro, r, server, old, _plain, said = _rotator(tmp_path, monkeypatch)
    tokens = []
    monkeypatch.setattr(ro, "rotate_matrix", lambda name, recreate=True: tokens.append(recreate))
    ro.reset_identity("home", by="Household Admin")
    rec = ai.latest(ai.load(r.env))["home"]
    assert rec["matrix_id"] == UID and rec["master_key"] == list(server.master["keys"].values())[0]
    assert rec["reset_by"] == "Household Admin"
    assert tokens == [False] and r.ups == ["home"]
    new = r.files[("logos-home-home", "matrix-recovery-key")].strip()
    assert new != old and not any(new in s for s in said)


def _script():
    loader = SourceFileLoader("logos_rotate_cli", str(REPO / "scripts" / "logos-rotate"))
    spec = importlib.util.spec_from_loader("logos_rotate_cli", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


class _Art:
    @staticmethod
    def _sibling(name):
        return rot


def test_script_refuses_a_busy_agent_and_asks_first(tmp_path, monkeypatch, capsys):
    cli = _script()
    ro, r, server, old, _plain, _said = _rotator(tmp_path, monkeypatch, busy=True)
    assert cli.main(["home", "recovery", "--yes"], art=_Art, rotator=ro) == 1
    assert "writing a reply" in capsys.readouterr().err and server.writes == []
    ro._busy = lambda n: False
    assert cli.main(["home", "recovery"], art=_Art, rotator=ro, ask=lambda q: "n") == 1
    assert server.writes == []
    assert cli.main(["home", "reset-identity"], art=_Art, rotator=ro, ask=lambda q: "yes") == 1   # must type the name
    assert server.writes == [] and not server.uploads
    assert cli.main(["home", "recovery", "--dry-run"], art=_Art, rotator=ro) == 0
    assert server.writes == []
    assert cli.main(["home", "recovery"], art=_Art, rotator=ro, ask=lambda q: "y") == 0
    assert r.files[("logos-home-home", "matrix-recovery-key")].strip() != old
    out = capsys.readouterr()
    assert old not in out.out + out.err
    assert cli.main(["home", "recovery", "--bogus"], art=_Art, rotator=ro) == 2


# ── the record ────────────────────────────────────────────────────────────────────────────────

def test_records_are_owner_only_and_the_newest_counts(tmp_path):
    env = {"LOGOS_HOME": str(tmp_path / "lh")}
    ai.record(env, "home", UID, "KEYONE", at=100)
    ai.record(env, "home", UID, "KEYTWO", by="Admin", at=200)
    ai.record(env, "gary", "@gary-agent:example.test", "KEYG", at=150)
    p = ai.path(env)
    assert stat.S_IMODE(p.stat().st_mode) == 0o600 and stat.S_IMODE(p.parent.stat().st_mode) == 0o700
    assert ai.latest(ai.load(env))["home"]["master_key"] == "KEYTWO"
    ai.unrecord(env, "home", "KEYTWO")
    assert ai.latest(ai.load(env))["home"]["master_key"] == "KEYONE"
    assert [r["agent"] for r in ai.view(ai.load(env), ["home"])] == ["home"]
