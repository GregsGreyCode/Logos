"""GET /api/v2/agents/identity-resets (gateway/agent_identity.py): the agent identity resets Logos made, for the
Logos chat to tell its own resets from changes it did not make. Signed-in people only, each the agents of their
household; nothing on the web writes them."""

import asyncio
import json

import pytest
from aiohttp import web
from aiohttp.test_utils import make_mocked_request

from gateway import agent_chat, agent_identity as ai, households_api
from gateway import dashboard_api


class Where:
    """gateway.households.Where, made up: who is in which household."""

    def __init__(self, homes, agents):
        self.homes, self._agents = homes, agents

    def person(self, u):
        return None if self.homes is None else self.homes.get(u)

    def agent(self, n):
        return self._agents.get(n)


class RT:
    def __init__(self, env):
        self.env = env


SHOWN = {"household": ["ann", "ben"], "ann": ["ann"], "ben": ["ben"], "rivers": ["sam"]}


@pytest.fixture
def setup(tmp_path, monkeypatch):
    env = {"LOGOS_HOME": str(tmp_path)}
    for name in SHOWN:
        ai.record(env, name, f"@{name}-agent:example.test", f"KEY{name.upper()}", at=100)
    state = {"user": None, "where": Where({"ann": "home", "ben": "home", "sam": "river"},
                                          {"household": "home", "ann": "home", "ben": "home", "rivers": "river"})}
    monkeypatch.setattr(agent_chat, "runtime_of", lambda backend: RT(env))
    monkeypatch.setattr(agent_chat, "sync_definitions", lambda rt, db: dict(SHOWN))
    monkeypatch.setattr(households_api, "where", lambda rt: state["where"])
    monkeypatch.setattr(dashboard_api, "_user", lambda request: state["user"])
    return state


def _get(state, username, role="user"):
    state["user"] = {"id": f"u-{username}" if username else "", "username": username or "", "role": role}
    req = make_mocked_request("GET", ai.ROUTE, app=web.Application())
    resp = asyncio.run(ai.handle_resets(req))
    return resp.status, json.loads(resp.body)


def test_signed_out_is_refused(setup):
    status, body = _get(setup, "")
    assert status == 401 and "resets" not in body


def test_a_member_sees_their_households_agents_only(setup):
    status, body = _get(setup, "ann")
    assert status == 200
    assert {r["agent"] for r in body["resets"]} == {"household", "ann", "ben"}
    assert set(body["resets"][0]) == {"agent", "matrix_id", "master_key", "reset_at", "reset_by"}


def test_another_households_person_sees_none_of_them(setup):
    status, body = _get(setup, "sam")
    assert {r["agent"] for r in body["resets"]} == {"rivers"}


def test_someone_in_no_household_sees_only_agents_they_use(setup, monkeypatch):
    monkeypatch.setattr(agent_chat, "sync_definitions", lambda rt, db: dict(SHOWN, ann=["ann", "zoe"]))
    _status, body = _get(setup, "zoe")
    assert {r["agent"] for r in body["resets"]} == {"ann"}


def test_whoever_manages_logos_sees_all(setup):
    _status, body = _get(setup, "admin", role="admin")
    assert {r["agent"] for r in body["resets"]} == set(SHOWN)


def test_no_households_means_one_household(setup):
    setup["where"] = Where(None, {})
    _status, body = _get(setup, "zoe")
    assert {r["agent"] for r in body["resets"]} == set(SHOWN)


def test_only_a_get_route_exists(tmp_path):
    from gateway import http_api
    home = tmp_path / "logos"
    home.mkdir()
    app = web.Application()
    http_api.add_routes(app, home)
    methods = {r.method for r in app.router.routes()
               if r.resource is not None and (r.resource.get_info().get("path") == ai.ROUTE)}
    assert methods <= {"GET", "HEAD"} and "GET" in methods
