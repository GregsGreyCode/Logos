"""gateway/panels_api.py: membership, the cache, CSRF, conflicts, from_event, delete rights."""
import asyncio

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import dashboard_api, panels, panels_api, shop_api

A, B, C = ("of_" + c * 24 for c in "abc")
ROOM = "!room:example.org"
SAM, JO, AGENT = "@sam:example.org", "@jo:example.org", "@gary-agent:example.org"
CSRF = {"headers": {"X-CSRF-Token": "t"}, "cookies": {"csrf_token": "t"}}


class Clock:
    t = 1_800_000_000.0

    def __call__(self):
        return self.t


class World:
    def __init__(self):
        self.members = [SAM, AGENT]
        self.levels = {SAM: 0}
        self.calls = 0
        self.down = False

    def my_id(self, username):
        return {"sam": SAM, "jo": JO}.get(username, "")

    def name_of(self, mxid):
        return mxid.lstrip("@").split(":")[0]

    def agent_login(self, agent):
        return AGENT, "tok"

    def members_of(self, token, room):
        self.calls += 1
        if self.down:
            raise OSError("down")
        return list(self.members)

    def power(self, token, room, mxid):
        return self.levels.get(mxid, 0)


def run(tmp_path, steps, world=None, user="sam", seen=None):
    world = world or World()
    results = []

    class W:
        my_id = staticmethod(world.my_id)
        name_of = staticmethod(world.name_of)
        agent_login = staticmethod(world.agent_login)
        power = staticmethod(world.power)

        @staticmethod
        def members(token, room):
            return world.members_of(token, room)

    async def fake_seen(request, oid):
        if oid not in (seen if seen is not None else (A, B, C)):
            raise web.HTTPNotFound()
        return "sam", {"agent": "gary"}, ""

    async def main():
        app = web.Application()
        clock = Clock()
        app["panels_store"] = panels.Panels(tmp_path / "p.db", clock)
        app["panels_world"] = W
        app["panels_clock"] = clock
        panels_api.register(app)
        async with TestClient(TestServer(app), **CSRF) as c:
            c.app_clock = clock
            for step in steps:
                results.append(await step(c, app))
    orig = (dashboard_api._user, shop_api._seen)
    dashboard_api._user = lambda request: {"id": "1", "username": user, "role": "user"}
    shop_api._seen = fake_seen
    try:
        asyncio.run(main())
    finally:
        dashboard_api._user, shop_api._seen = orig
    return results


async def make(c, **more):
    body = {"room": ROOM, "thread": "", "kind": "compare", "from_event": "$e1", "offers": [A, B]}
    body.update(more)
    r = await c.post("/api/v2/panels", json=body)
    return r.status, await r.json()


def test_make_get_list_and_poll(tmp_path):
    async def one(c, app):
        status, made = await make(c)
        g = await c.get(f"/api/v2/panels/{made['id']}")
        same = await c.get(f"/api/v2/panels/{made['id']}?v=1")
        stale = await c.get(f"/api/v2/panels/{made['id']}?v=0")
        lst = await c.get(f"/api/v2/panels?room={ROOM}&thread=")
        return status, made, await g.json(), await same.json(), await stale.json(), await lst.json()
    (status, made, got, same, stale, lst), = run(tmp_path, [one])
    assert status == 200 and made["kind"] == "compare" and made["v"] == 1 and made["by"] == "sam"
    assert got == made and made["data"] == {"offers": [{"id": A}, {"id": B}]} and made["can_delete"] is True
    assert same == {"same": True} and stale["v"] == 1
    assert lst == [{"id": made["id"], "kind": "compare", "title": "", "v": 1, "updated_at": made["updated_at"], "by": "sam"}]


def test_from_event_returns_the_same_panel(tmp_path):
    async def one(c, app):
        return (await make(c))[1]["id"], (await make(c))[1]["id"], (await make(c, from_event="$e2"))[1]["id"]
    (a, b, d), = run(tmp_path, [one])
    assert a == b != d


def test_a_non_member_gets_404_everywhere(tmp_path):
    w = World()
    w.members = [JO, AGENT]

    async def one(c, app):
        row = app["panels_store"].create(ROOM, "", "gary", "compare", "", {"offers": [{"id": A}, {"id": B}]}, JO)
        url = f"/api/v2/panels/{row['id']}"
        out = []
        for method, path, kw in (("get", "", {}), ("get", "/versions", {}), ("patch", "", {"json": {"v": 1, "ops": [{"op": "del", "id": A}]}}),
                                 ("post", "/restore", {"json": {"v": 1}}), ("delete", "", {})):
            out.append((await getattr(c, method)(url + path, **kw)).status)
        out.append(await (await c.get(f"/api/v2/panels?room={ROOM}")).json())
        out.append((await make(c))[0])
        return out, app["panels_store"].get(row["id"])["v"]
    (out, v), = run(tmp_path, [one], world=w)
    assert out == [404, 404, 404, 404, 404, [], 404] and v == 1


def test_a_member_who_left_is_refused_only_after_the_cache_runs_out(tmp_path):
    w = World()

    async def one(c, app):
        pid = (await make(c))[1]["id"]
        w.members = [AGENT]
        before = (await c.get(f"/api/v2/panels/{pid}")).status       # cached: still in
        c.app_clock.t += 31
        after = (await c.get(f"/api/v2/panels/{pid}")).status
        listed = await (await c.get(f"/api/v2/panels?room={ROOM}")).json()
        return before, after, listed
    (before, after, listed), = run(tmp_path, [one], world=w)
    assert (before, after, listed) == (200, 404, [])


def test_the_chat_server_being_down_is_a_503_not_a_yes(tmp_path):
    w = World()
    w.down = True

    async def one(c, app):
        return (await make(c))[0]
    assert run(tmp_path, [one], world=w) == [503]


def test_changes_need_the_csrf_token(tmp_path):
    async def no_csrf(c, app):
        pid = (await make(c))[1]["id"]
        out = []
        for method, path, kw in (("post", "", {"json": {"room": ROOM, "thread": "", "kind": "compare", "offers": [A, B]}}),
                                 ("patch", f"/{pid}", {"json": {"v": 1, "ops": []}}), ("delete", f"/{pid}", {}),
                                 ("post", f"/{pid}/restore", {"json": {"v": 1}})):
            r = await getattr(c, method)("/api/v2/panels" + path, headers={"X-CSRF-Token": "wrong"}, **kw)
            out.append(r.status)
        return out
    assert run(tmp_path, [no_csrf]) == [[403, 403, 403, 403]]


def test_edits_versions_restore_and_conflict(tmp_path):
    async def one(c, app):
        pid = (await make(c))[1]["id"]
        url = f"/api/v2/panels/{pid}"
        r1 = await c.patch(url, json={"v": 1, "ops": [{"op": "set", "id": A, "note": "cheap"}]})
        mine = await r1.json()
        app["panels_store"].update(pid, 2, [{"op": "set", "id": B, "pick": True}], "agent")
        other = await c.patch(url, json={"v": 2, "ops": [{"op": "set", "id": B, "note": "x"}]})        # stale, same item
        clash = (other.status, await other.json())
        ok = await c.patch(url, json={"v": 2, "ops": [{"op": "set", "id": A, "note": "cheaper"}]})      # stale, other item
        bad = await c.patch(url, json={"v": 3, "ops": [{"op": "set", "id": C, "note": "x"}]})
        notjson = await c.patch(url, data="nope")
        vers = await (await c.get(url + "/versions")).json()
        back = await c.post(url + "/restore", json={"v": 1})
        return r1.status, mine, clash, ok.status, await ok.json(), bad.status, notjson.status, vers, back.status, await back.json()
    (s1, mine, clash, sok, ok, sbad, snj, vers, sback, back), = run(tmp_path, [one])
    assert s1 == 200 and mine["v"] == 2 and mine["data"]["offers"][0]["note"] == "cheap"
    assert clash[0] == 409 and clash[1]["conflict"] == [B] and clash[1]["v"] == 3 and clash[1]["data"]["pick"] == B
    assert sok == 200 and ok["v"] == 4 and ok["data"]["pick"] == B and ok["data"]["offers"][0]["note"] == "cheaper"
    assert sbad == 400 and snj == 400
    assert [(v["v"], v["by"]) for v in vers][:2] == [(4, "sam"), (3, "agent")]
    assert sback == 200 and back["v"] == 5 and "note" not in back["data"]["offers"][0]


def test_adding_an_offer_checks_it_is_one_the_person_may_see(tmp_path):
    async def one(c, app):
        pid = (await make(c))[1]["id"]
        other = "of_" + "d" * 24
        r = await c.patch(f"/api/v2/panels/{pid}", json={"v": 1, "ops": [{"op": "add", "item": {"id": other}}]})
        ok = await c.patch(f"/api/v2/panels/{pid}", json={"v": 1, "ops": [{"op": "add", "item": {"id": C}}]})
        return r.status, ok.status
    assert run(tmp_path, [one]) == [(400, 200)]


def test_an_unknown_offer_is_refused_when_making(tmp_path):
    async def one(c, app):
        return (await make(c, offers=[A, "of_" + "e" * 24]))[0], (await make(c, offers=[A]))[0], (await make(c, kind="draft"))[0]
    assert run(tmp_path, [one], seen=(A, B)) == [(400, 400, 400)]


def test_delete_rights(tmp_path):
    w = World()

    async def one(c, app):
        pid = (await make(c))[1]["id"]
        one_to_one = (await (await c.get(f"/api/v2/panels/{pid}")).json())["can_delete"]
        w.members = [SAM, JO, AGENT]
        c.app_clock.t += 31
        group_member = (await (await c.get(f"/api/v2/panels/{pid}")).json())["can_delete"]
        refused = await c.delete(f"/api/v2/panels/{pid}")
        w.levels[SAM] = 50
        c.app_clock.t += 31
        admin = (await (await c.get(f"/api/v2/panels/{pid}")).json())["can_delete"]
        done = await c.delete(f"/api/v2/panels/{pid}")
        gone = await c.get(f"/api/v2/panels/{pid}")
        return one_to_one, group_member, refused.status, admin, done.status, gone.status
    assert run(tmp_path, [one], world=w) == [(True, False, 403, True, 200, 404)]


def test_a_one_to_one_chat_lets_the_person_delete(tmp_path):
    async def one(c, app):
        pid = (await make(c))[1]["id"]
        return (await c.delete(f"/api/v2/panels/{pid}")).status, len(await (await c.get(f"/api/v2/panels?room={ROOM}")).json())
    assert run(tmp_path, [one]) == [(200, 0)]


def test_bad_ids_and_places(tmp_path):
    async def one(c, app):
        return ((await c.get("/api/v2/panels/pn_nope")).status, (await c.get("/api/v2/panels?room=x")).status,
                (await c.get("/api/v2/panels/pn_" + "0" * 24)).status, (await make(c, room="x"))[0])
    assert run(tmp_path, [one]) == [(404, 400, 404, 400)]
