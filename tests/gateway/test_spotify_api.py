"""Settings › Spotify's routes (gateway/spotify_api.py, 8 Dec): always the signed-in person's own account, the app's
Client ID once by anyone and changed only by whoever manages Logos, the speaker only one Spotify lists, and nothing of a login in an answer."""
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
    monkeypatch.setattr(spotify.Account, "now", lambda self: {"playing": True, "device": "Echo Studio", "device_id": "d1",
                                                              "volume": 40, "title": "So What", "by": "Miles Davis"})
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


def test_set_up_is_for_anyone_once_a_different_app_only_for_whoever_manages_logos(world):
    other = "f" * 32

    async def steps(call):
        r, d = await call(ANN, "GET", "/api/v2/spotify")
        assert r.status == 200 and d["configured"] is False and d["can_configure"] is True and d["account"] is None
        r, d = await call(ANN, "PUT", "/api/v2/spotify/app", {"client_id": "nope"})
        assert r.status == 400 and "Client ID" in d["message"]
        r, _ = await call(ANN, "PUT", "/api/v2/spotify/app", {"client_id": CID}, csrf=False)
        assert r.status == 403 and not spotify.app_id(world)
        r, d = await call(ANN, "PUT", "/api/v2/spotify/app", {"client_id": CID})
        assert r.status == 200 and spotify.app_id(world) == CID
        # once it is there, a different one ends everyone's connection: only whoever manages Logos
        r, d = await call(ANN, "GET", "/api/v2/spotify")
        assert d["configured"] is True and d["can_configure"] is False
        r, d = await call(ANN, "PUT", "/api/v2/spotify/app", {"client_id": other})
        assert r.status == 403 and d["error"] == "forbidden" and spotify.app_id(world) == CID
        r, d = await call(GARY, "GET", "/api/v2/spotify")
        assert d["can_configure"] is True
        r, d = await call(GARY, "PUT", "/api/v2/spotify/app", {"client_id": other})
        assert r.status == 200 and spotify.app_id(world) == other
        for method, path in (("POST", "/api/v2/spotify/connect"), ("PUT", "/api/v2/spotify/player"), ("DELETE", "/api/v2/spotify")):
            r, _ = await call(ANN, method, path, {}, csrf=False)
            assert r.status == 403, path
    run(steps)


def test_someone_spotify_refuses_keeps_seeing_it_and_whoever_made_the_app_is_told(world, monkeypatch):
    from gateway import account_notices
    import gateway.auth.db as auth_db
    monkeypatch.setattr(auth_db, "list_users", lambda **k: (list(USERS.values()), len(USERS)))
    said = []

    async def say(app, person, title, link="", env=None):
        said.append((person, title, link))
    monkeypatch.setattr(account_notices, "say", say)

    def refuse(*a, **k):
        raise spotify.SpotifyError(403, "not_listed")
    monkeypatch.setattr(spotify, "finish", refuse)

    async def steps(call):
        r, _ = await call(ANN, "PUT", "/api/v2/spotify/app", {"client_id": CID})
        assert r.status == 200 and spotify.app_by(world) == "ann"
        r, d = await call(ANN, "GET", "/api/v2/spotify")
        assert d["is_owner"] is True and d["refused"] is False and d["waiting"] == []
        r, d = await call(GARY, "GET", "/api/v2/spotify")          # manages Logos, but the app is Ann's
        assert d["is_owner"] is False and "waiting" not in d
        for _ in range(2):                                         # told once, not at every try
            r, _ = await call(GARY, "GET", "/api/v2/spotify/callback?code=c&state=s")
            assert r.status == 302 and r.headers["Location"].endswith("?spotify=not-added")
        assert said == [("ann", "Gary needs adding to the Logos app at Spotify", "#/settings/spotify")]
        r, d = await call(GARY, "GET", "/api/v2/spotify")
        assert d["refused"] is True and d["owner"] == "Ann" and d["account"] is None
        r, d = await call(ANN, "GET", "/api/v2/spotify")
        assert d["waiting"] == ["Gary"]
        connect(world, "gary")                                     # added at Spotify, connected: nothing waits
        r, d = await call(GARY, "GET", "/api/v2/spotify")
        assert d["refused"] is False and d["account"]["name"] == "Gary"
        r, d = await call(ANN, "GET", "/api/v2/spotify")
        assert d["waiting"] == []
        # an app whose maker was not kept (added before 10 Dec): whoever manages Logos is who adds people
        spotify.set_app_id(world, CID)
        r, d = await call(GARY, "GET", "/api/v2/spotify")
        assert d["is_owner"] is True
        r, d = await call(ANN, "GET", "/api/v2/spotify")
        assert d["is_owner"] is False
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


def test_an_account_the_app_at_spotify_does_not_list_is_told_so(world, monkeypatch):
    spotify.set_app_id(world, CID)
    answer = {"status": 403}

    def finish(env, client_id, state, code, username, **k):
        raise spotify.SpotifyError(answer["status"], "")
    monkeypatch.setattr(spotify, "finish", finish)

    async def steps(call):
        r, _ = await call(ANN, "GET", "/api/v2/spotify/callback?code=c&state=s")
        assert r.status == 302 and r.headers["Location"].endswith("spotify=not-added")
        answer["status"] = 500
        r, _ = await call(ANN, "GET", "/api/v2/spotify/callback?code=c&state=s")
        assert r.headers["Location"].endswith("spotify=failed") and not spotify.connected(world, "ann")
    run(steps)


def test_what_is_shown_and_the_households_speaker(world):
    spotify.set_app_id(world, CID)
    connect(world, "ann")
    connect(world, "gary")

    async def steps(call):
        r, d = await call(ANN, "GET", "/api/v2/spotify")
        assert d["account"] == {"name": "Ann", "premium": True, "since": None} and d["others"] == ["Gary"]
        assert d["devices"] == DEVICES and d["player"] == {} and d["household"] == "Household"
        assert d["now"] == {"playing": True, "device": "Echo Studio", "title": "So What", "by": "Miles Davis"}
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


def test_the_music_widget_says_what_the_household_plays_and_its_buttons_change_it(world, monkeypatch):
    """8 Dec: Home's Music widget (GET /api/v2/spotify/now is what /api/v2/widgets/music answers with)."""
    plays = {"gary": {"playing": True, "device": "Echo Studio", "device_id": "d1", "volume": 40, "title": "So What",
                      "by": "Miles Davis"}}
    did = []
    monkeypatch.setattr(spotify.Account, "now", lambda self: dict(plays.get(self.username) or {}))
    monkeypatch.setattr(spotify.Account, "pause", lambda self: (did.append((self.username, "pause")),
                                                                plays[self.username].update(playing=False))[0])
    monkeypatch.setattr(spotify.Account, "play", lambda self, device_id, context="", uris=None: (
        did.append((self.username, "play")), plays[self.username].update(playing=True))[0])
    monkeypatch.setattr(spotify.Account, "skip", lambda self, back=False: (
        did.append((self.username, "previous" if back else "next")), plays[self.username].update(title="Blue in Green"))[0])
    monkeypatch.setattr(api, "SETTLE_S", 0)
    api._now_kept.clear()

    async def steps(call):
        r, d = await call(ANN, "GET", "/api/v2/spotify/now")
        assert r.status == 200 and d["configured"] is False and d["now"] is None and d["state"] == "ok"
        spotify.set_app_id(world, CID)
        r, d = await call(ANN, "GET", "/api/v2/spotify/now")
        assert d["configured"] is True and d["anyone"] is False and d["connected"] is False and d["now"] is None
        r, d = await call(ANN, "POST", "/api/v2/spotify/control", {"action": "pause"})
        assert r.status == 409 and d["error"] == "not_connected" and did == []
        connect(world, "gary")
        r, d = await call(ANN, "GET", "/api/v2/spotify/now")         # Ann has not connected: Gary's music, her household's
        assert d["anyone"] is True and d["connected"] is False
        assert d["now"] == {"title": "So What", "by": "Miles Davis", "device": "Echo Studio", "playing": True, "whose": ""}
        assert "secret" not in json.dumps(d)
        r, d = await call(ANN, "POST", "/api/v2/spotify/control", {"action": "pause"}, csrf=False)
        assert r.status == 403 and did == []
        r, d = await call(ANN, "POST", "/api/v2/spotify/control", {"action": "louder"})
        assert r.status == 400 and did == []
        r, d = await call(ANN, "POST", "/api/v2/spotify/control", {"action": "pause"})
        assert r.status == 200 and did == [("gary", "pause")] and d["now"]["playing"] is False and d["summary"] == "paused"
        r, d = await call(GARY, "POST", "/api/v2/spotify/control", {"action": "resume"})
        assert did[-1] == ("gary", "play") and d["now"]["playing"] is True and d["connected"] is True
        r, d = await call(GARY, "POST", "/api/v2/spotify/control", {"action": "next"})
        assert did[-1] == ("gary", "next") and d["now"]["title"] == "Blue in Green"
        r, d = await call(GARY, "POST", "/api/v2/spotify/control", {"action": "previous"})
        assert did[-1] == ("gary", "previous")
        connect(world, "ann")                                        # two accounts: whose music it is, is said
        r, d = await call(ANN, "GET", "/api/v2/spotify/now")
        assert d["now"]["whose"] == "Gary" and d["connected"] is True
        plays.clear()
        api._now_kept.clear()
        r, d = await call(ANN, "GET", "/api/v2/spotify/now")
        assert d["now"] is None and d["anyone"] is True
        r, d = await call(ANN, "POST", "/api/v2/spotify/control", {"action": "next"})
        assert r.status == 409 and d["error"] == "nothing"
    run(steps)


def test_the_music_widget_asks_spotify_once_for_everyone_looking_and_shows_nothing_outside_a_household(world, monkeypatch):
    asked = []
    monkeypatch.setattr(spotify.Account, "now", lambda self: (asked.append(self.username), {"playing": True, "device": "Echo Studio",
                                                                                            "title": "So What", "by": ""})[1])
    api._now_kept.clear()
    spotify.set_app_id(world, CID)
    connect(world, "gary")
    connect(world, "ann", stale=True)                                # a login Spotify no longer accepts is not asked

    async def steps(call):
        for _ in range(3):
            r, d = await call(GARY, "GET", "/api/v2/spotify/now")
            assert d["now"]["title"] == "So What" and d["now"]["whose"] == ""
        assert asked == ["gary"]
        monkeypatch.setattr(api, "_home", lambda request, username: ("", "", []))
        r, d = await call(GARY, "GET", "/api/v2/spotify/now")
        assert d["anyone"] is False and d["now"] is None
        r, d = await call(GARY, "POST", "/api/v2/spotify/control", {"action": "pause"})
        assert r.status == 409
    run(steps)


# ── Coming back from Spotify with the real sign-in check (10 Dec) ────────────────────────────────────────────────
# The session cookies are SameSite=Strict: a browser leaves them out of the request Spotify's page starts (the
# person pressed "Agree" there), so that request looks signed out. It must not end on the sign-in page.

def _real_sign_in(world, tmp_path, monkeypatch):
    """An app with the real auth middleware and Gary signed in: (the app, his cookies)."""
    from gateway.auth import db as auth_db, tokens
    from gateway.auth.middleware import _rate_store, auth_middleware
    from gateway.auth.password import hash_password
    from gateway import dashboard_api
    monkeypatch.setattr(auth_db, "_DB_PATH", None)
    monkeypatch.setenv("LOGOS_JWT_SECRET", "test-secret-spotify")
    monkeypatch.delenv("LOGOS_INTERNAL_TOKEN", raising=False)
    _rate_store.clear()
    auth_db.init_db(tmp_path)
    uid = auth_db.create_user(email="gary@example.org", username="gary", password_hash=hash_password("a long password"),
                              role="admin", display_name="Gary")
    uid = uid["id"] if isinstance(uid, dict) else uid
    monkeypatch.setattr(dashboard_api, "_user", lambda request: dict(GARY))
    spotify.set_app_id(world, CID)

    def finish(env, client_id, state, code, username, **k):
        began = spotify._starts.pop(state, None)
        if not began or began["username"] != username:
            raise spotify.Refused("not yours")
        connect(env, username)
        return {"name": "Gary", "premium": True}
    monkeypatch.setattr(spotify, "finish", finish)
    app = web.Application(middlewares=[auth_middleware])
    api.register(app)
    cookies = {"access_token": tokens.issue_access_token(uid, "gary@example.org", "admin"), "csrf_token": "t"}
    return app, cookies


PAGE = {"Accept": "text/html,application/xhtml+xml"}


def test_back_from_spotify_without_the_cookies_is_asked_again_not_sent_to_sign_in(world, tmp_path, monkeypatch):
    app, cookies = _real_sign_in(world, tmp_path, monkeypatch)

    async def go():
        async with TestClient(TestServer(app)) as c:
            r = await c.post("/api/v2/spotify/connect", cookies=cookies,
                             headers={"Origin": "https://logos.example", "X-CSRF-Token": "t"})
            state = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit((await r.json())["url"]).query))["state"]
            back = f"/api/v2/spotify/callback?code=c%22%3E%3Cb%3E&state={state}"
            # As the browser sends it after a press on Spotify's page: no cookies at all.
            r = await c.get(back, headers=PAGE, allow_redirects=False)
            page = await r.text()
            assert r.status == 200 and "Location" not in r.headers and "Set-Cookie" not in r.headers
            assert r.headers["Cache-Control"] == "no-store"
            again = back.replace("&", "&amp;") + "&amp;again=1"
            assert f'href="{again}"' in page and "<b>" not in page
            assert state in spotify._starts and not spotify.connected(world, "gary")     # nothing used up yet
            # The page asks for the same address again; Logos' own page started this one, so the cookies come along.
            r = await c.get(back + "&again=1", headers=PAGE, cookies=cookies, allow_redirects=False)
            assert r.status == 302 and r.headers["Location"] == "/#/settings/spotify?spotify=connected"
            assert spotify.connected(world, "gary") and state not in spotify._starts
    asyncio.run(go())


def test_back_from_spotify_signed_in_goes_straight_through_and_signed_out_is_asked_once_only(world, tmp_path, monkeypatch):
    app, cookies = _real_sign_in(world, tmp_path, monkeypatch)

    async def go():
        async with TestClient(TestServer(app)) as c:
            # Spotify sent the browser straight back (already agreed): the cookies are there, no page in between.
            r = await c.get("/api/v2/spotify/callback?error=access_denied&state=s", headers=PAGE, cookies=cookies,
                            allow_redirects=False)
            assert r.status == 302 and r.headers["Location"].endswith("spotify=cancelled")
            # Really signed out: asked again once, then the sign-in page, which opens Settings › Spotify afterwards.
            r = await c.get("/api/v2/spotify/callback?code=c&state=s&again=1", headers=PAGE, allow_redirects=False)
            assert r.status == 302 and r.headers["Location"] == "/login#/settings/spotify"
            # Nobody else's state does anything: made up, with a session, it is refused and nothing is kept.
            r = await c.get("/api/v2/spotify/callback?code=c&state=made-up", headers=PAGE, cookies=cookies,
                            allow_redirects=False)
            assert r.headers["Location"].endswith("spotify=expired") and not spotify.connected(world, "gary")
            # Only a page being opened gets the small page: anything else without a session is refused as before.
            r = await c.get("/api/v2/spotify/callback?code=c&state=s", allow_redirects=False)
            assert r.status == 401
            r = await c.get("/api/v2/spotify", headers=PAGE, allow_redirects=False)
            assert r.status == 302 and r.headers["Location"] == "/login"
    asyncio.run(go())


def test_an_account_whose_plan_spotify_does_not_say_is_not_called_not_premium(world):
    """10 Dec: Spotify's answer came without the plan, and every account read as "not Premium"."""
    path = spotify._login_file(world, "ann")
    spotify._write(path, {"refresh_token": "r", "name": "Ann", "premium": False})                  # kept before 10 Dec
    assert spotify.account(world, "ann")["premium"] is None
    spotify._write(path, {"refresh_token": "r", "name": "Ann", "premium": False, "product": ""})   # plan not said
    assert spotify.account(world, "ann")["premium"] is None
    spotify._write(path, {"refresh_token": "r", "name": "Ann", "premium": False, "product": "free"})
    assert spotify.account(world, "ann")["premium"] is False
    spotify._write(path, {"refresh_token": "r", "name": "Ann", "premium": True, "product": "premium"})
    assert spotify.account(world, "ann")["premium"] is True
