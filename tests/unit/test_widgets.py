"""F42: homelab widgets (gateway/widgets.py)."""
import asyncio
import json
import stat

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import widgets as w


# ── services ─────────────────────────────────────────────────────────────────────────────────

def test_services_are_read_one_per_line():
    got = w.parse_services("Home Assistant, http://192.0.2.20:8123\n\n# a note\nhttps://jellyfin.home/\n")
    assert got == [{"name": "Home Assistant", "url": "http://192.0.2.20:8123"},
                   {"name": "jellyfin.home", "url": "https://jellyfin.home/"}]
    for bad in ("", "Router, 192.0.2.1", "ftp://nas"):
        with pytest.raises(w.Problem):
            w.parse_services(bad)


def test_a_service_that_fails_or_does_not_answer_is_down_and_comes_first(unused_tcp_port_factory):
    async def ok(_):
        return web.Response(status=401, text="sign in")          # a login page: it answers, so up

    async def broken(_):
        return web.Response(status=502)

    async def run():
        app = web.Application()
        app.router.add_get("/ok", ok)
        app.router.add_get("/broken", broken)
        server = TestServer(app)
        await server.start_server()
        base = f"http://127.0.0.1:{server.port}"
        conf = {"services": f"Fine, {base}/ok\nBroken, {base}/broken\nGone, http://127.0.0.1:{unused_tcp_port_factory()}/"}
        memo = {}
        async with aiohttp.ClientSession(timeout=w.TIMEOUT) as s:
            first = await w.fetch_services(conf, s, memo)
            second = await w.fetch_services(conf, s, memo)
        await server.close()
        return first, second
    first, second = asyncio.run(run())
    assert first["state"] == "needs" and first["down"] == 2 and first["summary"] == "2 down"
    assert [i["name"] for i in first["items"]][-1] == "Fine"                    # problems first
    by = {i["name"]: i for i in first["items"]}
    assert by["Fine"]["up"] and by["Broken"]["detail"] == "error 502" and by["Gone"]["detail"] == "not answering"
    assert {i["name"]: i.get("since") for i in second["items"]}["Gone"] == by["Gone"]["since"]   # down since the first


@pytest.fixture
def unused_tcp_port_factory():
    import socket

    # Held (bound, never listening) until the test ends, so connecting is refused: a port picked and let go
    # could be taken meanwhile by another xdist worker's test server, which would then answer.
    held = []

    def free():
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        held.append(s)
        return s.getsockname()[1]
    yield free
    for s in held:
        s.close()


# ── servers (Proxmox) ────────────────────────────────────────────────────────────────────────

def test_proxmox_needs_https_and_a_full_token():
    with pytest.raises(w.Problem):
        w._proxmox_base("http://pve:8006")
    assert w._proxmox_base("https://192.0.2.10:8006/") == "https://192.0.2.10:8006"

    async def run():
        async with aiohttp.ClientSession() as s:
            await w.proxmox_get({"url": "https://pve:8006", "token_id": "no-bang", "secret": "x"}, s, "/nodes")
    with pytest.raises(w.Problem, match="token ID"):
        asyncio.run(run())


def test_nodes_become_meters_and_a_full_disk_needs_you(monkeypatch):
    nodes = [{"node": "pve", "status": "online", "cpu": 0.18, "mem": 41 * 2**30, "maxmem": 64 * 2**30,
              "disk": 96, "maxdisk": 100, "uptime": 23 * 86400},
             {"node": "spare", "status": "offline"}]

    async def fake_get(conf, session, path):
        assert path == "/nodes"
        return nodes
    monkeypatch.setattr(w, "proxmox_get", fake_get)
    d = asyncio.run(w.fetch_servers({}, None, {}))
    pve = d["items"][0]
    assert (pve["cpu"], pve["mem"], pve["disk"], pve["mem_total_gb"]) == (18, 64, 96, 64)
    assert d["state"] == "needs" and d["summary"] == "spare is offline"


# ── fetching: once per refresh, the last copy when the source is out of reach ────────────────

def kind(calls, fail=lambda: False):
    async def fetch(conf, session, memo):
        calls.append(1)
        if fail():
            raise w.Problem("Nothing answered at that address.")
        return {"state": "ok", "summary": f"call {len(calls)}"}
    return w.Kind("demo", "Demo", "home", 60, [w.Field("x", "X")], fetch)


def test_fetched_once_per_refresh_and_the_last_copy_kept_when_it_fails(tmp_path):
    now, calls, failing = [1000.0], [], [False]
    k = kind(calls, lambda: failing[0])
    ws = w.Widgets(tmp_path / "widgets.json", clock=lambda: now[0])
    w.save_all({"demo": {"x": 1}}, ws.path)

    async def run():
        a = await ws.get(k)
        b = await ws.get(k)                                   # within the minute: the same copy
        now[0] += 61
        failing[0] = True
        c = await ws.get(k)                                   # the source is out of reach
        await ws.session.close() if ws.session else None
        return a, b, c
    a, b, c = asyncio.run(run())
    assert len(calls) == 2 and a["summary"] == b["summary"] == "call 1"
    assert c["stale"] and c["summary"] == "call 1" and c["at"] == 1000.0 and "Nothing answered" in c["error"]


def test_not_set_up_and_never_reached(tmp_path):
    calls = []
    ws = w.Widgets(tmp_path / "widgets.json")
    assert asyncio.run(ws.get(kind(calls))) == {"state": "setup"} and calls == []
    w.save_all({"demo": {"x": 1}}, ws.path)
    out = asyncio.run(ws.get(kind(calls, lambda: True)))
    assert out["state"] == "unreachable" and "Nothing answered" in out["error"]


def test_needs_goes_to_notifications_for_who_may_see_it(tmp_path):
    ws = w.Widgets(tmp_path / "widgets.json")
    ws.cache = {"services": {"at": 5, "data": {"state": "needs", "summary": "1 down", "items": [{"name": "Nextcloud", "up": False}]}},
                "servers": {"at": 6, "data": {"state": "needs", "summary": "pve: disk 96%", "items": []}}}
    member = ws.needs(is_admin=False)
    assert [i["title"] for i in member] == ["Services: 1 down"] and member[0]["text"] == "Nextcloud"
    assert len(ws.needs(is_admin=True)) == 2


def test_backups_are_looked_at_hourly_without_home_open(tmp_path, monkeypatch):
    """Nobody opens Home: the watch's round still looks at Backups (hourly), so a failed export reaches
    Notifications (and a phone alert) for whoever manages Logos. Other widgets wait for Home."""
    t = {"now": 1_000_000.0}
    looks = []

    def export():
        looks.append(t["now"])
        return {"name": "Logos export", "kind": "logos", "ran": int(t["now"] - 3600), "ok": False, "detail": "failed"}   # last night's export failed
    monkeypatch.setattr(w, "logos_export_status", export)
    ws = w.Widgets(tmp_path / "widgets.json", clock=lambda: t["now"])

    async def rounds():
        try:
            assert await ws.check_in_background() == ["backups"]
            t["now"] += 120
            assert await ws.check_in_background() == []                     # the next round: not again yet
            t["now"] += w.BACKGROUND_EVERY
            assert await ws.check_in_background() == ["backups"]
        finally:
            if ws.session is not None:
                await ws.session.close()
    asyncio.run(rounds())
    assert len(looks) == 2 and set(ws.cache) == {"backups"}
    assert [i["title"] for i in ws.needs(is_admin=True)] == ["Backups: Logos export: failed"]
    assert ws.needs(is_admin=False) == []

# ── HTTP: who sees and sets what; a secret never comes back out ──────────────────────────────

@pytest.fixture
def app(tmp_path, monkeypatch):
    role = {"role": "admin"}
    monkeypatch.setattr(w, "_who", lambda request: {"role": role["role"], "username": "x", "id": "1"})
    monkeypatch.setattr("gateway.auth.middleware.require_csrf", lambda f: f)

    async def fake_test(self, kind, conf):
        if conf.get("secret") == "wrong":
            raise w.Problem("Proxmox refused the token: check the token ID and secret.")
        return {"state": "ok", "summary": "1 node"}
    monkeypatch.setattr(w.Widgets, "test", fake_test)
    a = web.Application()
    w.register(a, tmp_path / "widgets.json")
    a["role"] = role
    return a


def call(app, steps):
    async def run():
        out = []
        async with TestClient(TestServer(app)) as c:
            for role, method, path, body in steps:
                app["role"]["role"] = role
                r = await c.request(method, path, json=body)
                out.append((r.status, await r.json() if r.content_type == "application/json" else None))
        return out
    return asyncio.run(run())


def test_members_see_only_home_widgets_and_cannot_set_them_up(app):
    (s1, listing), (s2, _), (s3, _) = call(app, [
        ("user", "GET", "/api/v2/widgets", None),
        ("user", "GET", "/api/v2/widgets/servers", None),
        ("user", "PUT", "/api/v2/widgets/services", {"fields": {"services": "A, http://a"}}),
    ])
    ids = [k["id"] for k in listing["widgets"]]
    assert "services" in ids and not {"servers", "proxmox", "backups"} & set(ids)
    assert all("fields" not in k for k in listing["widgets"])
    assert s2 == 404 and s3 == 403


def test_setup_is_tried_then_saved_owner_only_and_the_secret_stays_here(app, tmp_path):
    conf = {"url": "https://pve:8006", "token_id": "logos@pve!home", "secret": "s3cret", "own_certificate": True}
    out = call(app, [
        ("admin", "PUT", "/api/v2/widgets/servers", {"fields": {**conf, "secret": "wrong"}}),
        ("admin", "PUT", "/api/v2/widgets/servers", {"fields": conf}),
        ("admin", "PUT", "/api/v2/widgets/servers", {"fields": {**conf, "secret": ""}}),   # blank: kept
        ("admin", "GET", "/api/v2/widgets", None),
    ])
    assert out[0][0] == 400 and "refused" in out[0][1]["error"]
    assert out[1] == (200, {"ok": True, "summary": "1 node"}) and out[2][0] == 200
    path = tmp_path / "widgets.json"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert json.loads(path.read_text())["servers"]["secret"] == "s3cret"
    listed = {k["id"]: k for k in out[3][1]["widgets"]}["servers"]
    assert listed["set_up"] and "s3cret" not in json.dumps(listed)
    assert {f["key"]: f.get("set") for f in listed["fields"]}["secret"] is True


def test_the_arrangement_may_name_the_new_widgets():
    from gateway import dashboard_api
    assert dashboard_api._pref_ok("widgets", ["weather", "services", "servers"])
    assert not dashboard_api._pref_ok("widgets", ["weather", "nope"])


# ── the second batch: Proxmox guests, backups, ad blocking, now playing, downloads, bookmarks ──

def serve_app(routes):
    """A local stand-in service; returns (base url, stop)."""
    async def start():
        app = web.Application()
        for method, path, handler in routes:
            app.router.add_route(method, path, handler)
        server = TestServer(app)
        await server.start_server()
        return server
    return start


def run_with(routes, fn):
    async def go():
        server = await serve_app(routes)()
        try:
            async with aiohttp.ClientSession(timeout=w.TIMEOUT) as s:
                return await fn(f"http://127.0.0.1:{server.port}", s)
        finally:
            await server.close()
    return asyncio.run(go())


def test_proxmox_guests_without_templates(monkeypatch):
    async def fake_get(conf, session, path):
        assert path.startswith("/cluster/resources")
        return [{"vmid": 110, "name": "logos", "status": "running", "type": "qemu", "cpu": 0.09, "mem": 6.1 * 2**30, "node": "pve"},
                {"vmid": 130, "name": "test", "status": "stopped", "type": "lxc", "node": "pve"},
                {"vmid": 9000, "name": "tmpl", "status": "stopped", "template": 1}]
    monkeypatch.setattr(w, "proxmox_get", fake_get)
    d = asyncio.run(w.fetch_guests({}, None, {}))
    assert [g["id"] for g in d["items"]] == [110, 130] and d["summary"] == "1 running · 1 stopped"
    assert d["items"][1]["kind"] == "container" and d["items"][0]["cpu"] == 9


def test_backups_late_or_failed_need_you(monkeypatch):
    now = time_now = __import__("time").time()
    monkeypatch.setattr(w, "logos_export_status", lambda: {"name": "Logos export", "kind": "logos", "ran": int(now - 3600), "ok": True, "detail": ""})

    async def fake_get(conf, session, path):
        if path == "/nodes":
            return [{"node": "pve"}]
        return [{"endtime": int(now - 9 * 86400), "status": "OK"}]                 # nine days ago: late
    monkeypatch.setattr(w, "proxmox_get", fake_get)
    d = asyncio.run(w.fetch_backups({}, None, {"with_conf": {"url": "https://pve:8006"}}))
    assert d["state"] == "needs" and d["summary"] == "Proxmox · pve: late"
    assert [i["name"] for i in d["items"]] == ["Proxmox · pve", "Logos export"]
    # without Servers set up: only Logos's own
    d = asyncio.run(w.fetch_backups({}, None, {}))
    assert d["state"] == "ok" and d["summary"] == "all 1 OK"


def test_pihole_signs_in_reads_and_always_signs_out():
    seen = []

    async def auth(r):
        body = await r.json()
        return web.json_response({"session": {"sid": "abc" if body["password"] == "right" else None}},
                                 status=200 if body["password"] == "right" else 401)

    async def summary(r):
        seen.append(r.headers.get("X-FTL-SID"))
        return web.json_response({"queries": {"total": 20940, "blocked": 4812}})

    async def top(r):
        return web.json_response({"domains": [{"domain": "ads.example"}, {"domain": "telemetry.example"}]})

    async def logout(r):
        seen.append("logout")
        return web.Response(status=204)
    routes = [("POST", "/api/auth", auth), ("GET", "/api/stats/summary", summary), ("GET", "/api/stats/top_domains", top),
              ("DELETE", "/api/auth", logout)]
    d = run_with(routes, lambda base, s: w.fetch_adblock({"product": "pihole", "url": base, "password": "right"}, s, {}))
    assert (d["percent"], d["blocked"], d["top"]) == (23, 4812, ["ads.example", "telemetry.example"])
    assert seen == ["abc", "logout"]
    with pytest.raises(w.Problem, match="refused the password"):
        run_with(routes, lambda base, s: w.fetch_adblock({"product": "pihole", "url": base, "password": "wrong"}, s, {}))


def test_adguard_with_its_login():
    async def stats(r):
        if r.headers.get("Authorization") != aiohttp.BasicAuth("admin", "pw").encode():
            return web.Response(status=401)
        return web.json_response({"num_dns_queries": 1000, "num_blocked_filtering": 150, "top_blocked_domains": [{"ads.example": 40}]})
    d = run_with([("GET", "/control/stats", stats)],
                 lambda base, s: w.fetch_adblock({"product": "adguard", "url": base, "username": "admin", "password": "pw"}, s, {}))
    assert (d["percent"], d["top"], d["summary"]) == (15, ["ads.example"], "AdGuard")


def test_jellyfin_now_playing():
    async def sessions(r):
        assert r.headers.get("X-Emby-Token") == "k"
        return web.json_response([
            {"DeviceName": "Living room TV", "UserName": "Béla", "PlayState": {"PositionTicks": 3720 * 10**7, "IsPaused": False},
             "NowPlayingItem": {"Name": "A film", "RunTimeTicks": 6420 * 10**7}},
            {"DeviceName": "Laptop", "UserName": "Gary", "PlayState": {"IsPaused": True},
             "NowPlayingItem": {"Name": "Ep", "SeriesName": "A series", "ParentIndexNumber": 2, "IndexNumber": 4}},
            {"DeviceName": "Phone"}])
    d = run_with([("GET", "/Sessions", sessions)], lambda base, s: w.fetch_playing({"url": base, "api_key": "k"}, s, {}))
    assert [i["title"] for i in d["items"]] == ["A film", "A series · S2 E4"] and d["items"][0]["percent"] == 58
    assert d["items"][1]["paused"] and d["summary"] == "2 playing"


def test_downloads_from_sonarr_and_radarr_with_a_stalled_one():
    async def queue(r):
        assert r.headers.get("X-Api-Key") == "k"
        return web.json_response({"records": [
            {"title": "Show S01E05", "size": 100, "sizeleft": 28, "timeleft": "00:04:00", "status": "downloading"},
            {"title": "Show S01E06", "size": 100, "sizeleft": 100, "status": "warning", "trackedDownloadState": "importBlocked"}]})

    async def calendar(r):
        return web.json_response([{}, {}, {}, {}])
    routes = [("GET", "/api/v3/queue", queue), ("GET", "/api/v3/calendar", calendar)]
    d = run_with(routes, lambda base, s: w.fetch_downloads({"sonarr_url": base, "sonarr_key": "k"}, s, {}))
    assert [i["percent"] for i in d["items"]] == [72, 0] and d["items"][1]["stalled"]
    assert d["state"] == "needs" and d["summary"] == "1 stalled" and d["upcoming"] == 4
    with pytest.raises(w.Problem, match="Sonarr, Radarr"):
        asyncio.run(w.fetch_downloads({}, None, {}))


def test_proxmox_shares_the_servers_setup_and_backups_needs_none(app, tmp_path):
    conf = {"url": "https://pve:8006", "token_id": "logos@pve!home", "secret": "s3cret", "own_certificate": True}
    out = call(app, [
        ("admin", "GET", "/api/v2/widgets", None),
        ("admin", "PUT", "/api/v2/widgets/proxmox", {"fields": conf}),      # set up from the Proxmox widget
        ("admin", "GET", "/api/v2/widgets", None),
    ])
    before = {k["id"]: k for k in out[0][1]["widgets"]}
    after = {k["id"]: k for k in out[2][1]["widgets"]}
    assert not before["proxmox"]["set_up"] and before["backups"]["set_up"] and before["proxmox"]["uses"] == "servers"
    assert [f["key"] for f in before["proxmox"]["fields"]] == ["url", "token_id", "secret", "own_certificate"]
    assert after["proxmox"]["set_up"] and after["servers"]["set_up"]
    assert set(json.loads((tmp_path / "widgets.json").read_text())) == {"servers"}


# ── the third batch: energy and UPS, network, cameras, Plex ──────────────────────────────────

def ha_routes(states):
    async def all_states(r):
        if r.headers.get("Authorization") != "Bearer t":
            return web.Response(status=401)
        return web.json_response(states)
    return [("GET", "/api/states", all_states)]


STATES = [
    {"entity_id": "sensor.house_power", "state": "0.412", "attributes": {"unit_of_measurement": "kW", "device_class": "power"}},
    {"entity_id": "sensor.energy_today", "state": "6.84", "attributes": {"device_class": "energy"}},
    {"entity_id": "sensor.ups_battery", "state": "100", "attributes": {"device_class": "battery"}},
    {"entity_id": "sensor.ups_status", "state": "Online", "attributes": {}},
    {"entity_id": "sensor.ups_runtime", "state": "2280", "attributes": {"unit_of_measurement": "s"}},
]


def test_energy_from_home_assistant_with_the_ups(monkeypatch):
    conf = {"power": "sensor.house_power", "energy": "sensor.energy_today", "price": "25",
            "ups_battery": "sensor.ups_battery", "ups_status": "sensor.ups_status", "ups_runtime": "sensor.ups_runtime"}

    def go(states, conf):
        def fn(base, s):
            monkeypatch.setattr(w, "_ha", lambda: {"url": base, "token": "t"})
            return w.fetch_energy(conf, s, {})
        return run_with(ha_routes(states), fn)
    d = go(STATES, conf)
    assert (d["power_w"], d["energy_kwh"], d["cost"]) == (412, 6.8, 1.71)
    assert d["ups"]["minutes"] == 38 and d["state"] == "ok" and d["summary"] == "UPS on mains"
    on_batt = [dict(s, state="On Battery") if s["entity_id"] == "sensor.ups_status" else s for s in STATES]
    d = go(on_batt, conf)
    assert d["state"] == "needs" and d["summary"] == "UPS on battery · 38 min left"
    with pytest.raises(w.Problem, match="no sensor.nope. Some it has: sensor.house_power"):
        go(STATES, {"power": "sensor.nope"})


def test_energy_without_home_assistant_says_so(monkeypatch):
    from gateway import house_host

    def no_ha(env):
        raise house_host.HouseError("no ~/.config/logos/home-assistant")
    monkeypatch.setattr(house_host, "ha_settings", no_ha)
    with pytest.raises(w.Problem, match="not connected to Home Assistant"):
        asyncio.run(w.fetch_energy({"power": "sensor.x"}, None, {}))


def test_network_from_speedtest_tracker_and_much_slower_than_usual():
    speed = {"down": 512e6}

    async def latest(r):
        if r.headers.get("Authorization") != "Bearer k":
            return web.Response(status=401)
        return web.json_response({"data": {"download_bits": speed["down"], "upload_bits": 96e6, "ping": 9.2, "created_at": "2026-11-23 07:00"}})
    memo = {}

    def once(base, s):
        return w.fetch_network({"url": base, "token": "k"}, s, memo)
    routes = [("GET", "/api/v1/results/latest", latest)]
    for _ in range(5):
        d = run_with(routes, once)
    assert (d["down"], d["up"], d["ping"], d["state"]) == (512, 96, 9, "ok")
    speed["down"] = 120e6
    d = run_with(routes, once)
    assert d["state"] == "needs" and d["summary"] == "slow: 120 Mbit/s (usually 512)"
    with pytest.raises(w.Problem, match="refused the API token"):
        run_with(routes, lambda base, s: w.fetch_network({"url": base, "token": "bad"}, s, {}))


def frigate_routes():
    async def config(r):
        return web.json_response({"cameras": {"front_door": {}, "hallway": {}, "old": {"enabled": False}}})

    async def events(r):
        if r.query["camera"] == "front_door":
            return web.json_response([{"label": "person", "start_time": 1795369320}])
        return web.json_response([])

    async def latest(r):
        return web.Response(body=b"\xff\xd8jpeg", content_type="image/jpeg")
    return [("GET", "/api/config", config), ("GET", "/api/events", events), ("GET", "/api/{cam}/latest.jpg", latest)]


def test_cameras_from_frigate():
    d = run_with(frigate_routes(), lambda base, s: w.fetch_cameras({"url": base}, s, {}))
    assert d["items"] == [{"name": "front_door", "label": "person", "at": 1795369320}, {"name": "hallway", "label": "", "at": None}]
    assert d["summary"] == "2 cameras"


def test_a_snapshot_comes_through_logos_only_for_a_known_camera_and_an_admin(app, tmp_path):
    async def run():
        server = await serve_app(frigate_routes())()
        try:
            w.save_all({"cameras": {"url": f"http://127.0.0.1:{server.port}"}}, tmp_path / "widgets.json")
            app["widgets"].cache["cameras"] = {"data": {"items": [{"name": "front_door"}]}}
            out = []
            async with TestClient(TestServer(app)) as c:
                for role, cam in (("admin", "front_door"), ("admin", "not_a_camera"), ("user", "front_door")):
                    app["role"]["role"] = role
                    r = await c.get(f"/api/v2/widgets/cameras/snapshot/{cam}")
                    out.append((r.status, r.content_type, await r.read() if r.status == 200 else b""))
            return out
        finally:
            await server.close()
    out = asyncio.run(run())
    assert out[0] == (200, "image/jpeg", b"\xff\xd8jpeg")
    assert [s for s, _, _ in out[1:]] == [404, 404]


def test_plex_now_playing():
    async def sessions(r):
        assert r.headers.get("X-Plex-Token") == "tok"
        return web.json_response({"MediaContainer": {"Metadata": [
            {"title": "Ep", "grandparentTitle": "A series", "parentIndex": 2, "index": 4, "duration": 2800000, "viewOffset": 600000,
             "Player": {"title": "Laptop", "state": "paused"}, "User": {"title": "Gary"}}]}})
    d = run_with([("GET", "/status/sessions", sessions)],
                 lambda base, s: w.fetch_playing({"product": "plex", "url": base, "api_key": "tok"}, s, {}))
    assert d["items"][0]["title"] == "A series · S2 E4" and d["items"][0]["paused"] and d["items"][0]["percent"] == 21


def test_a_widget_may_be_chosen_compact_or_full_by_each_person():
    from gateway import dashboard_api as d
    assert d._pref_ok("widget_sizes", {"lists": "full"}) and d._pref_ok("widget_sizes", {})
    assert not d._pref_ok("widget_sizes", {"lists": "huge"})          # a size it does not have
    # every widget has both (24 Nov), the homelab ones too; never a widget that does not exist
    assert d._pref_ok("widget_sizes", {"weather": "compact", "lights": "full", "services": "compact", "agents": "full"})
    assert not d._pref_ok("widget_sizes", {"tiles": "full"})
    assert not d._pref_ok("widget_sizes", "full")


# ── the Las Vegas sign: your own text and RSS or Atom feeds ──────────────────────────────────

RSS = """<?xml version="1.0"?><rss version="2.0"><channel><title>Prices</title>
<item><title>BTC $64,210 (+1.2%)</title><link>http://x/1</link></item>
<item><title><![CDATA[ETH <b>$3,120</b> &amp; rising]]></title></item>
<item><title>   </title></item></channel></rss>"""
ATOM = """<feed xmlns="http://www.w3.org/2005/Atom"><title>Stocks</title>
<entry><title>ACME 123.4 ▲ 0.8%</title></entry><entry><title type="html">&lt;i&gt;GLOBEX&lt;/i&gt; 55.0</title></entry></feed>"""


def test_feeds_give_their_item_titles_as_plain_text():
    assert w.parse_feed(RSS) == ["BTC $64,210 (+1.2%)", "ETH $3,120 & rising"]
    assert w.parse_feed(ATOM) == ["ACME 123.4 ▲ 0.8%", "GLOBEX 55.0"]
    assert len(w.parse_feed("<rss><channel>" + "".join(f"<item><title>t{i}</title></item>" for i in range(40)) + "</channel></rss>")) == w.FEED_ITEMS


def test_what_is_not_a_feed_or_is_unsafe_is_refused_in_plain_words():
    for bad, why in (("<html><body>hello</body></html>", "no items"), ("not xml at all <<", "did not give an RSS"),
                     ("<rss><channel></channel></rss>", "no items"),
                     ('<?xml version="1.0"?><!DOCTYPE lolz [<!ENTITY a "aaaa">]><rss><channel><item><title>&a;</title></item></channel></rss>', "features Logos does not read")):
        with pytest.raises(w.Problem, match=why):
            w.parse_feed(bad)


def feed_routes(state):
    async def stocks(r):
        return web.Response(text=RSS, content_type="application/rss+xml")

    async def crypto(r):
        return web.Response(text=ATOM, content_type="application/atom+xml")

    async def gone(r):
        return web.Response(status=503)

    async def huge(r):
        return web.Response(text="<rss>" + "x" * (w.FEED_MAX_BYTES + 10) + "</rss>")
    return [("GET", "/stocks.rss", stocks), ("GET", "/crypto.atom", crypto), ("GET", "/gone", gone), ("GET", "/huge", huge)]


def test_the_sign_shows_your_text_then_each_feed_and_survives_a_feed_that_fails():
    def go(conf):
        return run_with(feed_routes(None), lambda base, s: w.fetch_marquee({k: (v.replace("BASE", base) if isinstance(v, str) else v) for k, v in conf.items()}, s, {}))
    d = go({"text": "Welcome home\n# a note\nBins out tonight", "feeds": "BASE/stocks.rss\nBASE/crypto.atom", "speed": "slow"})
    assert [i["text"] for i in d["items"]] == ["Welcome home", "Bins out tonight", "BTC $64,210 (+1.2%)", "ETH $3,120 & rising", "ACME 123.4 ▲ 0.8%", "GLOBEX 55.0"]
    assert d["speed"] == "slow" and d["state"] == "ok" and d["problems"] == []
    d = go({"text": "Hi", "feeds": "BASE/gone\nBASE/stocks.rss"})
    assert [i["text"] for i in d["items"]][-2:] == ["BTC $64,210 (+1.2%)", "ETH $3,120 & rising"]
    assert len(d["problems"]) == 1 and "503" in d["problems"][0] and "1 feed not answering" == d["summary"]
    assert go({"text": "Just this"})["items"] == [{"text": "Just this", "source": "text"}]
    with pytest.raises(w.Problem, match="503"):
        go({"feeds": "BASE/gone"})
    with pytest.raises(w.Problem, match="too big"):
        go({"feeds": "BASE/huge"})
    with pytest.raises(w.Problem, match="Write some text"):
        go({"text": "  \n", "feeds": ""})
    with pytest.raises(w.Problem, match="Up to 5"):
        go({"feeds": "\n".join(f"BASE/stocks.rss?{i}" for i in range(6))})
    with pytest.raises(w.Problem, match="start it with http"):
        go({"feeds": "ftp://example.com/x"})


def test_the_sign_is_for_everyone_at_home_and_set_up_by_whoever_manages_logos(app):
    out = call(app, [("user", "GET", "/api/v2/widgets", None), ("user", "PUT", "/api/v2/widgets/marquee", {"fields": {"text": "hi"}})])
    assert "marquee" in [k["id"] for k in out[0][1]["widgets"]] and out[1][0] == 403
    assert w.KINDS["marquee"].who == "home" and not any(f.required for f in w.KINDS["marquee"].fields)


def test_the_looks_and_the_desktop_widget_layout_are_validated_by_the_server():
    from gateway import dashboard_api as d
    assert set(d.LOOKS) == {"glass", "hud", "warm", "paper", "pop", "blueprint", "broadsheet", "clay", "contrast", "amber"}
    ok = {"lists": {"x": 6, "y": 0, "w": 6, "h": 0}, "weather": {"x": 0, "y": 8, "w": 4, "h": 30}}
    assert d._pref_ok("widget_grid", ok) and d._pref_ok("widget_grid", {})
    assert d._pref_ok("widget_grid", {"lists": {"x": 0, "y": 20000, "w": 6, "h": 5000}})        # far down, very tall: allowed
    for bad in ({"lists": {"x": 7, "y": 0, "w": 6, "h": 0}},            # runs off the 12 columns
                {"lists": {"x": 0, "y": 0, "w": 0, "h": 0}},            # no width
                {"lists": {"x": 0, "y": -1, "w": 6, "h": 0}},
                {"lists": {"x": 0, "y": 0, "w": 6, "h": 0, "extra": 1}},
                {"nonsense": {"x": 0, "y": 0, "w": 6, "h": 0}},         # not a widget
                {"lists": {"x": "0", "y": 0, "w": 6, "h": 0}}, {"lists": {"x": True, "y": 0, "w": 6, "h": 0}},
                [], "x", {"lists": None}):
        assert not d._pref_ok("widget_grid", bad), bad


def test_the_models_page_layout_is_validated_by_the_server():
    # 8 Dec: the Models page's blocks are arranged like Home's widgets (gateway/ui/board.js); each person's own.
    from gateway import dashboard_api as d
    ok = {"queue": {"x": 0, "y": 0, "w": 12, "h": 0}, "server-192-0-2-10-8080": {"x": 0, "y": 40, "w": 6, "h": 30}}
    assert d._pref_ok("models_grid", ok) and d._pref_ok("models_grid", {})
    for bad in ({"queue": {"x": 7, "y": 0, "w": 6, "h": 0}}, {"queue": {"x": 0, "y": 0, "w": 0, "h": 0}},
                {"queue": {"x": 0, "y": 0, "w": 6, "h": 0, "hs": "full"}}, {"Queue!": {"x": 0, "y": 0, "w": 6, "h": 0}},
                {"": {"x": 0, "y": 0, "w": 6, "h": 0}}, {"queue": {"x": True, "y": 0, "w": 6, "h": 0}}, [], "x", {"queue": None},
                {f"b{i}": {"x": 0, "y": 0, "w": 6, "h": 0} for i in range(41)}):
        assert not d._pref_ok("models_grid", bad), bad
    assert d._pref_ok("models_order", ["queue", "speed", "server-192-0-2-10-8080"]) and d._pref_ok("models_order", [])
    for bad in (["queue", "queue"], ["Queue"], [1], "queue", ["x" * 81]):
        assert not d._pref_ok("models_order", bad), bad
    assert d._pref_ok("models_folded", ["pc", "ground"]) and d._pref_ok("models_shown", ["queue", "overtime"]) and not d._pref_ok("models_shown", ["a b"])
    assert d._pref_ok("models_grid_width", 1180) and not d._pref_ok("models_grid_width", "1180") and not d._pref_ok("models_grid_width", -1)


def test_the_list_home_opened_on_is_still_accepted_though_no_longer_read():
    from gateway import dashboard_api as d
    assert d._pref_ok("home_list_first", "Shopping list") and d._pref_ok("home_list_first", "")
    for bad in ("x" * 201, ["Shopping list"], 3, None):
        assert not d._pref_ok("home_list_first", bad), bad


def test_the_lists_order_is_validated_by_the_server():
    from gateway import dashboard_api as d
    assert d._pref_ok("lists_order", []) and d._pref_ok("lists_order", ["personal/Video games", "shared/Shopping list", "shared/a/b"])
    for bad in (["personal/x", "personal/x"],                  # twice
                ["mine/x"], ["personal/"], ["x"], [3], ["shared/" + "x" * 201],
                ["shared/x%d" % i for i in range(d.MAX_LISTS_ORDER + 1)],
                "shared/x", {"shared/x": 1}, None):
        assert not d._pref_ok("lists_order", bad), bad


def test_the_models_dashboard_range_is_validated_by_the_server():
    from gateway import dashboard_api as d
    assert all(d._pref_ok("models_range", r) for r in ("1h", "24h", "7d", "30d"))
    assert not d._pref_ok("models_range", "1y") and not d._pref_ok("models_range", 24)


def test_the_phone_layout_and_its_own_list_are_validated_by_the_server():
    from gateway import dashboard_api as d
    assert d._pref_ok("phone_layout", "same") and d._pref_ok("phone_layout", "own")
    assert not d._pref_ok("phone_layout", "mine") and not d._pref_ok("phone_layout", True)
    ok = [{"id": "weather", "size": "compact"}, {"id": "lists", "size": "full"}, {"id": "marquee", "size": "full"}]
    assert d._pref_ok("widget_phone", ok) and d._pref_ok("widget_phone", [])
    for bad in ([{"id": "weather", "size": "big"}],                                   # not a size
                [{"id": "nonsense", "size": "full"}],                                 # not a widget
                [{"id": "weather", "size": "full"}, {"id": "weather", "size": "compact"}],   # twice
                [{"id": "weather"}], [{"id": "weather", "size": "full", "x": 1}], ["weather"],
                {"weather": "full"}, "x", None, [{"id": "weather", "size": "full"}] * 41):
        assert not d._pref_ok("widget_phone", bad), bad


def test_the_phone_tabs_are_validated_by_the_server():
    # F51: your own bottom bar on a phone, Home first, 2 to 5 screens (30 Nov)
    from gateway import dashboard_api as d
    for ok in (["home", "chat"], ["home", "chat", "calendar", "lists"], ["home", "lists", "settings", "noticeboard", "brain"],
               ["home", "people", "models"]):
        assert d._pref_ok("phone_tabs", ok), ok
    for bad in (["home"], [], ["home", "chat", "calendar", "lists", "brain", "agents"],    # too few, too many
                ["chat", "home"],                                                            # Home not first
                ["home", "chat", "chat"],                                                    # twice
                ["home", "nonsense"], ["home", "updates"], ["home", 3], ["home", None],      # not a screen
                ["home", ["chat"]], "home,chat", {"home": 1}, None):
        assert not d._pref_ok("phone_tabs", bad), bad


def test_the_side_menu_is_validated_by_the_server():
    # The desktop's side menu (3 Dec): the screens between Home and Settings, in order; none is fine (all under More)
    from gateway import dashboard_api as d
    for ok in ([], ["chat"], ["lists", "chat", "calendar"], ["chat", "noticeboard", "calendar", "lists", "brain", "agents"]):
        assert d._pref_ok("side_nav", ok), ok
    for bad in (["home"], ["settings"], ["people"], ["chat", "chat"], ["nonsense"], [3], [None], "chat", {"chat": 1}, None):
        assert not d._pref_ok("side_nav", bad), bad


def test_calendar_colours_are_validated_by_the_server():
    from gateway import dashboard_api as d
    assert d._pref_ok("calendar_colours", {}) and d._pref_ok("calendar_colours", {"personal": "#ff00aa", "household": "#123456"})
    for bad in ([], {"personal": "red"}, {"Personal!": "#ffffff"}, {"personal": "#fff"}, {f"k{i}": "#000000" for i in range(41)}):
        assert not d._pref_ok("calendar_colours", bad), bad


def test_calendar_switches_are_kept_with_the_login_and_validated():
    # F53: the Calendar screen's on/off switches, a list of calendar keys switched off
    from gateway import dashboard_api as d
    assert d._pref_ok("calendar_hidden", []) and d._pref_ok("calendar_hidden", ["bela", "household", "birthdays"])
    for bad in ({}, "bela", ["bela", "bela"], ["Béla"], [1], [""], [f"k{i}" for i in range(41)], None):
        assert not d._pref_ok("calendar_hidden", bad), bad


def test_services_times_are_averaged_over_the_last_half_hour(monkeypatch):
    import asyncio
    from gateway import widgets as w
    answers = iter([100, 300, 2600])

    async def probe(session, url):
        m = next(answers)
        return {"up": True, "ms": m, "slow": m > w.SLOW_MS}
    monkeypatch.setattr(w, "_probe", probe)
    memo, conf = {}, {"services": "Box, http://box"}
    got = [asyncio.run(w.fetch_services(conf, None, memo))["items"][0] for _ in range(3)]
    assert [g["ms"] for g in got] == [100, 200, 1000] and got[-1]["last_ms"] == 2600
    assert got[-1]["slow"] is False and got[-1]["samples"] == 3        # one slow answer does not flag it


def test_a_saved_widget_place_may_say_which_size_its_height_was_stretched_at():
    from gateway import dashboard_api as d
    assert d._pref_ok("widget_grid", {"agents": {"x": 0, "y": 0, "w": 4, "h": 30, "hs": "full"}})
    assert d._pref_ok("widget_grid", {"agents": {"x": 0, "y": 0, "w": 4, "h": 0}})
    assert not d._pref_ok("widget_grid", {"agents": {"x": 0, "y": 0, "w": 4, "h": 30, "hs": "huge"}})


# ── the household widgets on everyone's Home (2 Dec: "add the non admin ones to all users") ──────────────────

def test_household_widgets_are_put_on_everyones_home_once():
    from gateway.dashboard_api import offer_widgets, _pref_ok
    alex = {"id": "2", "role": "user"}
    out = offer_widgets(alex, {"widgets": ["weather", "lists"]}, ["marquee", "agents"])
    assert out["widgets"] == ["weather", "lists", "marquee", "agents"] and out["widgets_offered"] == ["marquee", "agents"]
    assert _pref_ok("widgets", out["widgets"]) and _pref_ok("widgets_offered", out["widgets_offered"])
    # taken off later: never put back; a new one set up later still comes
    later = offer_widgets(alex, {"widgets": ["weather", "lists", "agents"], "widgets_offered": out["widgets_offered"]},
                          ["marquee", "agents", "bookmarks"])
    assert later["widgets"] == ["weather", "lists", "agents", "bookmarks"]
    assert offer_widgets(alex, {"widgets": ["weather"], "widgets_offered": ["marquee"]}, ["marquee"]) is None
    # never arranged: Home's first look, then the widgets; a phone with its own list gets them too
    fresh = offer_widgets(alex, {"widget_phone": [{"id": "weather", "size": "compact"}]}, ["marquee"])
    assert fresh["widgets"][-1] == "marquee" and fresh["widgets"][0] == "weather"
    assert fresh["widget_phone"] == [{"id": "weather", "size": "compact"}, {"id": "marquee", "size": "full"}]
    assert _pref_ok("widget_phone", fresh["widget_phone"])


def test_whoever_set_them_up_keeps_their_home_as_arranged():
    from gateway.dashboard_api import offer_widgets
    out = offer_widgets({"id": "1", "role": "admin"}, {"widgets": ["weather"]}, ["marquee"])
    assert "widgets" not in out or out["widgets"] == ["weather"]
    assert out["widgets_offered"] == ["marquee"]


def test_household_ready_leaves_out_admin_only_and_not_set_up(tmp_path):
    from gateway import widgets
    p = tmp_path / "widgets.json"
    widgets.save_all({widgets.KINDS["marquee"].conf_id: {"text": "x"}, widgets.KINDS["network"].conf_id: {"url": "x"}}, p)
    ready = widgets.household_ready(p)
    assert "marquee" in ready and "network" not in ready and "servers" not in ready
    assert all(widgets.KINDS[k].who == "home" for k in ready)
    assert "timers" in ready and "music" not in ready           # 8 Dec: Music is added by whoever wants it
    assert widgets.needs_no_setup(widgets.KINDS["music"]) and widgets.KINDS["music"].extra.get("per_user")
    q = widgets.KINDS["queue"]                                   # 8 Dec: the model's queue, for whoever manages Logos
    assert q.who == "admin" and widgets.needs_no_setup(q) and "queue" not in ready
