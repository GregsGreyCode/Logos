"""One agent's own look for your messages (11 Dec): the pref chat_mine_for, {agent: style}, over chat_mine."""
import asyncio
import json

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import dashboard_api as d


def test_the_pref_is_a_map_of_agent_names_to_known_styles():
    assert d._pref_ok("chat_mine_for", {}) and d._pref_ok("chat_mine_for", {"alex": "pill", "household": "bubble"})
    for bad in ({"alex": "sparkly"}, {"Alex": "pill"}, {"": "pill"}, {"a b": "pill"}, {"alex": 3}, {"alex": ""},
                {"x" * 41: "pill"}, {"a%d" % i: "pill" for i in range(41)}, ["alex"], "pill", None, {1: "pill"}):
        assert not d._pref_ok("chat_mine_for", bad), bad
    assert d._pref_ok("chat_mine", "heading") and not d._pref_ok("chat_mine", "same")      # the general one has no "same"


def test_saving_keeps_only_agents_you_may_use(monkeypatch):
    rows = {}

    class Db:
        def get_user_settings(self, uid):
            return rows.get(uid)

        def update_user_settings(self, uid, **fields):
            rows.setdefault(uid, {}).update(fields)
    monkeypatch.setattr(d, "auth_db", Db())
    monkeypatch.setattr(d, "_user", lambda r: {"id": "u1", "username": "alex", "display_name": "Alex", "role": "user"})

    async def visible(request, username):
        return {"alex": {}, "household": {}}
    monkeypatch.setattr(d, "_visible_agents", visible)

    async def run():
        app = web.Application()
        app.router.add_put("/api/v2/me/prefs", d.handle_set_prefs)
        async with TestClient(TestServer(app)) as c:
            good = await c.put("/api/v2/me/prefs", json={"chat_mine_for": {"alex": "pill", "robin": "band", "gone": "note"}})
            bad = await c.put("/api/v2/me/prefs", json={"chat_mine_for": {"alex": "nope"}})
            return good.status, await good.json(), bad.status
    status, body, bad = asyncio.run(run())
    assert status == 200 and bad == 400
    assert body["chat_mine_for"] == {"alex": "pill"}                  # robin is not one of alex's agents; gone is nobody's
    assert json.loads(rows["u1"]["ui_prefs"])["chat_mine_for"] == {"alex": "pill"}
    assert d.prefs_of("u1")["chat_mine_for"] == {"alex": "pill"}
