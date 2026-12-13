"""The routes of exporting an agent (gateway/agent_export_api.py, 7 Dec): the person themselves and whoever manages
Logos, nobody else; the passphrase is in no log; the file comes down as it is on the disk; delete deletes."""
import asyncio
import json
import os
import threading
import types

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import agent_export as ax
from gateway import agent_export_api as api
from gateway import households as hh

# Made-up people. Gary manages Logos; Ann is the household admin of Ann and Bob's household; Tom is in another.
GARY = {"id": "u-gary", "username": "gary", "display_name": "Gary", "role": "admin"}
ANN = {"id": "u-ann", "username": "ann", "display_name": "Ann", "role": "user"}
BOB = {"id": "u-bob", "username": "bob", "display_name": "Bob", "role": "user"}
TOM = {"id": "u-tom", "username": "tom", "display_name": "Tom", "role": "user"}
USERS = {u["id"]: u for u in (GARY, ANN, BOB, TOM)}
PASS = "a long passphrase"


class FakeExporter:
    """Makes a small file where a real export would be, and remembers what it was asked."""

    def __init__(self, env):
        self.env, self.asked, self.fail, self.hold = env, [], None, None

    def why_not(self, username):
        return None if username in ("ann", "bob", "gary") else "They have no agent of their own here."

    def build(self, username, passphrase, by="", progress=None):
        self.asked.append((username, passphrase, by))
        progress("Copying its brain, memories, photos and documents")
        if self.hold is not None:
            self.hold.wait(5)
        if self.fail:
            raise self.fail
        d = ax._dir(self.env, username, make=True)
        export_id = os.urandom(8).hex()
        (d / f"{export_id}{ax.SUFFIX}").write_bytes(b"LOGOSAGX" + b"x" * 5000)
        meta = {"id": export_id, "username": username, "created": 1_800_000_000, "expires": 1_800_000_000 + 7 * 86400,
                "by": by, "bytes": 5008, "parts": [{"name": "brain", "what": "Its brain", "bytes": 10}]}
        (d / f"{export_id}.json").write_text(json.dumps(meta))
        return meta


@pytest.fixture
def world(tmp_path, monkeypatch):
    from gateway import dashboard_api
    from gateway.auth import middleware
    import gateway.auth.db as auth_db
    env = {"HOME": str(tmp_path), "LOGOS_HOME": str(tmp_path / "logos"), "LOGOS_PEOPLE_DIR": str(tmp_path / "people")}
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    hh.write(env, {"households": [{"id": "household", "name": "Household", "agent": "household", "addons": {}, "admins": ["ann"]},
                                  {"id": "rivers", "name": "The Rivers", "agent": "household-rivers", "addons": {}, "admins": []}],
                   "people": {"tom": "rivers"}})
    audit = []
    monkeypatch.setattr(dashboard_api, "_user", lambda request: dict(USERS[request["current_user"]["sub"]]))
    monkeypatch.setattr(auth_db, "get_user_by_id", lambda uid: dict(USERS[uid]) if uid in USERS else None)
    monkeypatch.setattr(auth_db, "get_user_by_username", lambda n: next((dict(u) for u in USERS.values() if u["username"] == n), None))
    monkeypatch.setattr(auth_db, "write_audit_log", lambda by, action, **k: audit.append((by, action, k)))
    middleware._rate_store.clear()
    ex = FakeExporter(env)
    return types.SimpleNamespace(env=env, ex=ex, audit=audit, who=GARY)


def run(world, steps):
    """One small app with the real routes (CSRF and all), signed in as ``world.who`` at each request."""
    @web.middleware
    async def signed_in(request, handler):
        request["current_user"] = {"sub": world.who["id"], "role": world.who["role"]}
        return await handler(request)

    async def go():
        app = web.Application(middlewares=[signed_in])
        app["sandbox_backend"] = object()
        app["export_factory"] = lambda: world.ex
        api.register(app)
        async with TestClient(TestServer(app)) as c:
            c.session.cookie_jar.update_cookies({"csrf_token": "t"})

            async def call(user, method, path, body=None, csrf=True):
                world.who = user
                r = await c.request(method, path, json=body, headers={"X-CSRF-Token": "t"} if csrf else {})
                raw = await r.read()
                try:
                    data = json.loads(raw)
                except ValueError:
                    data = raw
                return r, data

            async def settle(username):
                task = (app.get("export_jobs") or {}).get(username, {}).get("task")
                if task:
                    await task
            return await steps(call, settle)
    return asyncio.run(go())


def test_who_may_export_whose_agent(world):
    async def steps(call, settle):
        seen = {}
        for who, target in ((ANN, "ann"), (GARY, "ann"), (GARY, "gary"), (BOB, "ann"), (ANN, "bob"), (TOM, "ann"),
                            (BOB, "nobody"), (GARY, "nobody")):
            for method, path, body in (("GET", f"/api/v2/people/{target}/exports", None),
                                       ("POST", f"/api/v2/people/{target}/exports", {"passphrase": PASS}),
                                       ("GET", f"/api/v2/people/{target}/exports/0123456789abcdef/download", None),
                                       ("DELETE", f"/api/v2/people/{target}/exports/0123456789abcdef", None)):
                r, _ = await call(who, method, path, body)
                await settle(target)
                seen.setdefault((who["username"], target), []).append(r.status)
        return seen
    seen = run(world, steps)
    assert seen[("ann", "ann")] == [200, 202, 404, 404]             # themselves
    assert seen[("gary", "ann")] == [200, 202, 404, 404]            # whoever manages Logos: anyone's
    assert seen[("gary", "gary")] == [200, 202, 404, 404]
    assert seen[("bob", "ann")] == [403] * 4                        # another member of the same household
    assert seen[("ann", "bob")] == [403] * 4                        # their household's admin: not theirs to take
    assert seen[("tom", "ann")] == [403] * 4
    assert seen[("bob", "nobody")] == [403] * 4                     # and not told whether there is such a person
    assert seen[("gary", "nobody")] == [404] * 4
    assert {a[0] for a in world.ex.asked} == {"ann", "gary"}


def test_an_export_from_start_to_delete(world):
    async def steps(call, settle):
        r, d = await call(ANN, "GET", "/api/v2/people/ann/exports")
        assert d["can"] and d["exports"] == [] and d["job"] is None and d["min_passphrase"] >= 10 and d["keep_days"] == 7
        r, d = await call(ANN, "POST", "/api/v2/people/ann/exports", {"passphrase": PASS}, csrf=False)
        assert r.status == 403                                              # a change needs the CSRF token
        for bad in ("short", "", None, " " + PASS, "x" * 300):
            r, d = await call(ANN, "POST", "/api/v2/people/ann/exports", {"passphrase": bad})
            assert r.status == 400 and "passphrase" in d["message"], bad
        world.ex.hold = threading.Event()
        r, d = await call(ANN, "POST", "/api/v2/people/ann/exports", {"passphrase": PASS})
        assert r.status == 202 and d["job"]["state"] == "running"
        r, d = await call(ANN, "GET", "/api/v2/people/ann/exports")
        assert d["job"]["state"] == "running" and not d["can"]
        r, d = await call(GARY, "POST", "/api/v2/people/ann/exports", {"passphrase": PASS})
        assert r.status == 409                                              # one at a time for a person
        world.ex.hold.set()
        await settle("ann")
        r, d = await call(ANN, "GET", "/api/v2/people/ann/exports")
        assert d["job"]["state"] == "done" and len(d["exports"]) == 1 and d["exports"][0]["by"] == "ann"
        eid = d["exports"][0]["id"]
        assert d["job"]["id"] == eid and PASS not in json.dumps(d)
        r, raw = await call(GARY, "GET", f"/api/v2/people/ann/exports/{eid}/download")
        assert r.status == 200 and raw == b"LOGOSAGX" + b"x" * 5000
        assert r.headers["Content-Disposition"].startswith('attachment; filename="ann-agent-') and r.headers["Cache-Control"] == "no-store"
        assert r.headers["Content-Disposition"].endswith('.logos-agent"')
        r, _ = await call(BOB, "GET", f"/api/v2/people/ann/exports/{eid}/download")
        assert r.status == 403
        r, _ = await call(GARY, "GET", f"/api/v2/people/gary/exports/{eid}/download")
        assert r.status == 404                                              # an export is its person's, by its id alone never
        r, _ = await call(ANN, "GET", "/api/v2/people/ann/exports/..%2F..%2Fx/download")
        assert r.status == 404
        r, _ = await call(ANN, "DELETE", f"/api/v2/people/ann/exports/{eid}", csrf=False)
        assert r.status == 403
        r, _ = await call(ANN, "DELETE", f"/api/v2/people/ann/exports/{eid}")
        assert r.status == 200
        r, d = await call(ANN, "GET", "/api/v2/people/ann/exports")
        assert d["exports"] == [] and d["job"] is None
        r, _ = await call(ANN, "GET", f"/api/v2/people/ann/exports/{eid}/download")
        assert r.status == 404
    run(world, steps)
    assert world.ex.asked == [("ann", PASS, "ann")]
    assert [a[1] for a in world.audit] == ["agent_export_started", "agent_export_downloaded", "agent_export_deleted"]
    assert PASS not in repr(world.audit)                                    # the passphrase is in no log
    assert not list((ax.folder(world.env) / "ann").glob("*"))


def test_an_export_that_fails_says_so_and_no_agent_says_why(world, caplog):
    async def steps(call, settle):
        world.ex.fail = ax.ExportError("The conversations could not be copied.")
        await call(ANN, "POST", "/api/v2/people/ann/exports", {"passphrase": PASS})
        await settle("ann")
        r, d = await call(ANN, "GET", "/api/v2/people/ann/exports")
        assert d["job"]["state"] == "failed" and d["job"]["error"] == "The conversations could not be copied." and d["can"]
        world.ex.fail = RuntimeError(f"boom {PASS}")
        await call(ANN, "POST", "/api/v2/people/ann/exports", {"passphrase": PASS})
        await settle("ann")
        r, d = await call(ANN, "GET", "/api/v2/people/ann/exports")
        assert d["job"]["error"] == "The export could not be made."
        r, d = await call(GARY, "GET", "/api/v2/people/tom/exports")
        assert not d["can"] and "no agent of their own" in d["why_not"]
        r, d = await call(GARY, "POST", "/api/v2/people/tom/exports", {"passphrase": PASS})
        assert r.status == 409 and "no agent" in d["message"]
    with caplog.at_level("DEBUG"):
        run(world, steps)
    assert PASS not in caplog.text


def test_starting_is_rate_limited(world):
    async def steps(call, settle):
        got = []
        for _ in range(api.STARTS_PER_HOUR + 2):
            r, _d = await call(ANN, "POST", "/api/v2/people/ann/exports", {"passphrase": PASS})
            await settle("ann")
            got.append(r.status)
        return got
    got = run(world, steps)
    assert got == [202] * api.STARTS_PER_HOUR + [429, 429]


def test_a_listing_drops_the_exports_of_more_than_a_week_ago(world):
    async def steps(call, settle):
        await call(ANN, "POST", "/api/v2/people/ann/exports", {"passphrase": PASS})
        await settle("ann")                                                 # the fake's file says it was made in 2027
        r, d = await call(ANN, "GET", "/api/v2/people/ann/exports")
        return d
    import time
    d = ax.folder(world.env)
    out = run(world, steps)
    assert (out["exports"] == []) == (time.time() > 1_800_000_000 + 7 * 86400)
    meta = next((d / "ann").glob("*.json"), None)
    if meta is not None:                                                    # until then: made old by hand
        row = json.loads(meta.read_text())
        row["created"] = time.time() - 8 * 86400
        meta.write_text(json.dumps(row))
        assert ax.sweep(world.env) == 1 and (d / "ann").is_dir()            # emptied just now: kept a while
        ax.sweep(world.env, time.time() + ax.FOLDER_GRACE_S + 1)
        assert not (d / "ann").exists()                                     # empty and unused past the grace: gone
