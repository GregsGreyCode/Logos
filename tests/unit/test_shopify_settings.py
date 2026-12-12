"""gateway/shopify_settings.py: Settings › Shopify (who may, mode 0600, the secret never returned, one token request)."""
import asyncio
import os
import stat

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import shopify_settings as ss

SECRET = "shpss_not_a_real_secret"


@pytest.fixture
def client(tmp_path, monkeypatch):
    env = {"XDG_CONFIG_HOME": str(tmp_path)}
    who = {"username": "gary", "role": "admin"}
    applied, checks = [], []
    monkeypatch.setattr(ss, "_user", lambda r: dict(who))
    monkeypatch.setattr(ss, "_env", lambda r: env)
    monkeypatch.setattr(ss, "_runtime", lambda r: "runtime")
    monkeypatch.setattr(ss, "apply_reader", lambda rt: applied.append(rt) or "applied")
    monkeypatch.setattr(ss, "reader_problem", lambda app: "")
    answer = {"v": ("connected", "Connected")}

    def check(k, s, p):
        checks.append((k, s, p))
        return answer["v"]
    monkeypatch.setattr(ss, "check", check)

    def make():
        app = web.Application()
        app.router.add_get("/s", ss.handle_get)
        app.router.add_put("/s", ss.handle_put)
        app.router.add_post("/s/test", ss.handle_test)
        app.router.add_delete("/s", ss.handle_delete)
        return app

    def call(method, path, body=None):
        async def go():
            async with TestClient(TestServer(make())) as c:
                r = await c.request(method, path, json=body)
                return r.status, await r.json()
        return asyncio.run(go())
    return call, env, who, applied, checks, answer, tmp_path


def test_only_an_admin(client):
    call, env, who, applied, *_ = client
    who["role"] = "user"
    for m, p in (("GET", "/s"), ("PUT", "/s"), ("POST", "/s/test"), ("DELETE", "/s")):
        assert call(m, p, {"api_key": "k", "client_secret": SECRET})[0] == 403
    assert applied == [] and not (client[6] / "logos" / "shopify").exists()


def test_save_writes_a_private_file_applies_and_never_returns_the_secret(client):
    call, env, who, applied, checks, answer, tmp = client
    assert call("GET", "/s")[1] == {"saved": False, "api_key": "", "profile": "", "state": "none"}
    s, out = call("PUT", "/s", {"api_key": "key1", "client_secret": SECRET})
    assert s == 200 and out == {"saved": True, "api_key": "key1", "profile": "", "state": "connected"} and applied == ["runtime"]
    path = tmp / "logos" / "shopify"
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    assert path.read_text() == f"SHOPIFY_CLIENT_ID=key1\nSHOPIFY_CLIENT_SECRET={SECRET}\n"
    assert SECRET not in str(call("GET", "/s")) and SECRET not in str(out)


def test_a_blank_secret_keeps_the_saved_one_and_a_profile_is_kept(client):
    call, env, who, applied, checks, *_ = client
    call("PUT", "/s", {"api_key": "key1", "client_secret": SECRET})
    s, out = call("PUT", "/s", {"api_key": "key2", "client_secret": "", "profile": "https://profiles.example.org/p.json"})
    assert s == 200 and out["profile"] == "https://profiles.example.org/p.json" and out["api_key"] == "key2"
    assert (client[6] / "logos" / "shopify").read_text() == (
        f"SHOPIFY_CLIENT_ID=key2\nSHOPIFY_CLIENT_SECRET={SECRET}\nSHOPIFY_AGENT_PROFILE=https://profiles.example.org/p.json\n")


@pytest.mark.parametrize("body", [{}, {"api_key": "k"}, {"client_secret": SECRET}, {"api_key": "k l", "client_secret": SECRET},
                                  {"api_key": "k", "client_secret": SECRET, "profile": "http://x.example.org/p.json"},
                                  {"api_key": "k\nX=1", "client_secret": SECRET}])
def test_bad_fields_are_refused_and_nothing_is_written(client, body):
    call, env, who, applied, *_ = client
    s, out = call("PUT", "/s", body)
    assert s == 400 and out["error"] == "refused" and applied == [] and not (client[6] / "logos" / "shopify").exists()


def test_test_makes_one_check_saves_nothing_and_says_the_state(client):
    call, env, who, applied, checks, answer, tmp = client
    s, out = call("POST", "/s/test", {"api_key": "k", "client_secret": SECRET})
    assert (s, out) == (200, {"state": "connected", "message": "Connected"}) and len(checks) == 1
    assert applied == [] and not (tmp / "logos" / "shopify").exists()
    answer["v"] = ("refused", "Key refused")
    assert call("POST", "/s/test", {"api_key": "k", "client_secret": SECRET})[1]["message"] == "Key refused"
    assert SECRET not in str(out)


def test_state_follows_the_check_and_the_reader(client, monkeypatch):
    call, env, who, applied, checks, answer, tmp = client
    answer["v"] = ("refused", "Key refused")
    assert call("PUT", "/s", {"api_key": "k", "client_secret": SECRET})[1]["state"] == "refused"
    answer["v"] = ("connected", "Connected")
    monkeypatch.setattr(ss, "reader_problem", lambda app: "profile")
    assert call("PUT", "/s", {"api_key": "k", "client_secret": SECRET})[1]["state"] == "profile"


def test_remove_deletes_the_file_and_applies(client):
    call, env, who, applied, checks, answer, tmp = client
    call("PUT", "/s", {"api_key": "k", "client_secret": SECRET})
    s, out = call("DELETE", "/s")
    assert s == 200 and out["saved"] is False and not (tmp / "logos" / "shopify").exists() and len(applied) == 2
    assert call("DELETE", "/s")[0] == 200


def test_a_reader_that_will_not_restart_is_said(client, monkeypatch):
    call, *_ = client

    def boom(rt):
        raise RuntimeError("x")
    monkeypatch.setattr(ss, "apply_reader", boom)
    s, out = call("PUT", "/s", {"api_key": "k", "client_secret": SECRET})
    assert s == 502 and "Saved" in out["message"]
