"""Settings › Spotify's routes (gateway/spotify_api.py, 8 Dec): always the signed-in person's own account, the app's
Client ID only by whoever manages Logos, the speaker only one Spotify lists, and nothing of a login in an answer."""
import asyncio
import json
import urllib.parse

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import spotify, spotify_api as api

GARY = {"id": "u-gary", "username": "gary", "display_name": "Gary", "role": "admin"}
ANN = {"id": "u-ann", "username": "ann", "display_name": "Ann", "role": "user"}
USERS = {u["id"]: u for u in (GARY, ANN)}
CID = "0123456789abcdef0123456789abcdef"
DEVICES = [{"id": "d1", "name": "Echo Studio", "type": "Speaker", "active": False, "volume": 30}]


@pytest.fixture
def world(tmp_path, monkeypatch):
    from gateway import dashboard_api
    env = {"XDG_CONFIG_HOME": str(tmp_path), "HOME": str(tmp_path)}
    monkeypatch.setattr(dashboard_api, "_user", lambda request: dict(USERS[request["current_user"]["sub"]]))
    monkeypatch.setattr(api, "_env", lambda request: env)
    monkeypatch.setattr(api, "_home", lambda request, username: ("household", "Household",
                                                                 [(u["username"], u["display_name"]) for u in USERS.values()
                                                                  if u["username"] != username]))
    monkeypatch.setattr(spotify.Account, "devices", lambda self: list(DEVICES))
    spotify._starts.clear()
    return env


def run(steps):
    who = {"u": GARY}

    @web.middleware
    async def signed_in(request, handler):
        request["current_user"] = {"sub": who["u"]["id"], "role": who["u"]["role"]}
        return await handler(request)

    async def go():
        app = web.Application(middlewares=[signed_in])
        api.register(app)
        async with TestClient(TestServer(app)) as c:
            c.session.cookie_jar.update_cookies({"csrf_token": "t"})

            async def call(user, method, path, body=None, csrf=True, origin="https://logos.example"):
                who["u"] = user
                headers = {"Origin": origin}
                if csrf:
                    headers["X-CSRF-Token"] = "t"
                r = await c.request(method, path, json=body, headers=headers, allow_redirects=False)
                raw = await r.read()
                try:
                    return r, json.loads(raw)
                except ValueError:
                    return r, raw
            return await steps(call)
    return asyncio.run(go())


def connect(env, username, **more):
    spotify._write(spotify._login_file(env, username), {"refresh_token": "secret-refresh", "access_token": "secret-access",
                                                        "expires": 9e12, "name": username.capitalize(), "premium": True, **more})


def test_set_up_is_for_whoever_manages_logos_and_changes_need_the_csrf_token(world):
    async def steps(call):
        r, d = await call(ANN, "GET", "/api/v2/spotify")
        assert r.status == 200 and d["configured"] is False and d["can_configure"] is False and d["account"] is None
        r, d = await call(ANN, "PUT", "/api/v2/spotify/app", {"client_id": CID})
        assert r.status == 403 and not spotify.app_id(world)
        r, d = await call(GARY, "PUT", "/api/v2/spotify/app", {"client_id": "nope"})
        assert r.status == 400 and "Client ID" in d["message"]
        r, _ = await call(GARY, "PUT", "/api/v2/spotify/app", {"client_id": CID}, csrf=False)
        assert r.status == 403 and not spotify.app_id(world)
        r, d = await call(GARY, "PUT", "/api/v2/spotify/app", {"client_id": CID})
        assert r.status == 200 and spotify.app_id(world) == CID
        for method, path in (("POST", "/api/v2/spotify/connect"), ("PUT", "/api/v2/spotify/player"), ("DELETE", "/api/v2/spotify")):
            r, _ = await call(ANN, method, path, {}, csrf=False)
            assert r.status == 403, path
    run(steps)


def test_connecting_goes_to_spotify_and_comes_back_only_for_whoever_started(world, monkeypatch):
    spotify.set_app_id(world, CID)

    def finish(env, client_id, state, code, username, **k):
        began = spotify._starts.pop(state, None)
        if not began or began["username"] != username:
            raise spotify.Refused("not yours")
        connect(env, username)
        return {"name": username.capitalize(), "premium": True}
    monkeypatch.setattr(spotify, "finish", finish)

    async def steps(call):
        r, d = await call(ANN, "POST", "/api/v2/spotify/connect", origin="http://192.168.1.5:8091")
        assert r.status == 400 and "https" in d["message"]
        r, d = await call(ANN, "POST", "/api/v2/spotify/connect")
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(d["url"]).query))
        assert d["url"].startswith("https://accounts.spotify.com/authorize?")
        assert q["redirect_uri"] == "https://logos.example/api/v2/spotify/callback" and q["client_id"] == CID
        r, _ = await call(GARY, "GET", f"/api/v2/spotify/callback?code=c&state={q['state']}")
        assert r.status == 302 and r.headers["Location"].endswith("spotify=expired") and not spotify.connected(world, "gary")
        r, d = await call(ANN, "POST", "/api/v2/spotify/connect")
        state = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(d["url"]).query))["state"]
        r, _ = await call(ANN, "GET", "/api/v2/spotify/callback?error=access_denied&state=" + state)
        assert r.headers["Location"].endswith("spotify=cancelled")
        r, _ = await call(ANN, "GET", f"/api/v2/spotify/callback?code=c&state={state}")
        assert r.status == 302 and r.headers["Location"] == "/#/settings/spotify?spotify=connected"
        assert spotify.connected(world, "ann") and not spotify.connected(world, "gary")
    run(steps)


def test_what_is_shown_and_the_households_speaker(world):
    spotify.set_app_id(world, CID)
    connect(world, "ann")
    connect(world, "gary")

    async def steps(call):
        r, d = await call(ANN, "GET", "/api/v2/spotify")
        assert d["account"] == {"name": "Ann", "premium": True, "since": None} and d["others"] == ["Gary"]
        assert d["devices"] == DEVICES and d["player"] == {} and d["household"] == "Household"
        assert "secret" not in json.dumps(d)
        r, d = await call(ANN, "PUT", "/api/v2/spotify/player", {"name": "Someone's TV", "id": "x9"})
        assert r.status == 400 and spotify.player(world, "household") == {}
        r, d = await call(ANN, "PUT", "/api/v2/spotify/player", {"name": "Echo Studio", "id": "d1"})
        assert r.status == 200 and d["player"] == {"name": "Echo Studio", "id": "d1"}
        r, d = await call(GARY, "GET", "/api/v2/spotify")
        assert d["player"] == {"name": "Echo Studio", "id": "d1"}           # the household's, not one person's
        r, d = await call(ANN, "DELETE", "/api/v2/spotify")
        assert r.status == 200 and not spotify.connected(world, "ann") and spotify.connected(world, "gary")
        r, d = await call(ANN, "PUT", "/api/v2/spotify/player", {"name": "", "id": ""})
        assert r.status == 400                                                # not connected: nothing to choose from
        r, d = await call(GARY, "PUT", "/api/v2/spotify/player", {"name": ""})
        assert r.status == 200 and d["player"] == {}
    run(steps)
