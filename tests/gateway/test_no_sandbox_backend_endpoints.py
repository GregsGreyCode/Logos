"""S1.5: with the OpenShell 0.0.x runtime gone, chat/cancel answer a
well-formed 503 and /instances returns an empty shape. (The sandbox,
cluster and model-route list stubs went away with their panels in S1.10.)"""

from __future__ import annotations

import asyncio
import json

from aiohttp import web
from aiohttp.test_utils import make_mocked_request

from gateway import http_api
from gateway.sandbox_backend import NullBackend


def _req(method="GET", path="/", match_info=None):
    app = web.Application()
    app["sandbox_backend"] = NullBackend()
    req = make_mocked_request(method, path, app=app, match_info=match_info or {})
    req["current_user"] = {"sub": "u1", "role": "admin"}
    return req


def _run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


def _body(resp):
    return json.loads(resp.body)


def test_chat_cancel_is_503_no_agents_running():
    resp = _run(http_api._handle_chat_cancel(
        _req("POST", "/chat/t1/cancel", {"task_id": "t1"})))
    assert resp.status == 503
    body = _body(resp)
    assert body["error"] == "no_agents_running"
    assert "E2" in body["message"]


# ── Stopping a reply: only the person whose web chat it is (privacy audit, 4 Dec) ──────────────────────────────────

class _Client:
    def __init__(self):
        self.stopped = []

    async def stop_run(self, task_id):
        self.stopped.append(task_id)


class _Runtime:
    def __init__(self, owners):
        self.owners = owners

    def load(self, name):
        return {"name": name, "owners": self.owners}


class _Links:
    def __init__(self, owners=None):
        self.runtime = _Runtime(owners)
        self.c = _Client()

    async def client(self, name):
        return self.c


def _cancel(user, owners=None, runs=None):
    app = web.Application()
    app["sandbox_backend"] = NullBackend()
    app["agent_links"] = links = _Links(owners)
    app["chat_runs"] = {"t1": ("alpha", "u1")} if runs is None else runs
    req = make_mocked_request("POST", "/chat/t1/cancel", app=app, match_info={"task_id": "t1"})
    req["current_user"] = user
    return _run(http_api._handle_chat_cancel(req)), links.c.stopped


def _names(monkeypatch):
    names = {"u1": "anna", "u2": "ben", "a1": "root"}
    monkeypatch.setattr(http_api.auth_db, "get_user_by_id", lambda uid: {"id": uid, "username": names.get(uid, "")})


def test_the_person_who_started_a_reply_may_stop_it(monkeypatch):
    _names(monkeypatch)
    resp, stopped = _cancel({"sub": "u1", "role": "user"}, owners=["anna"])
    assert resp.status == 200 and stopped == ["t1"]


def test_someone_else_cannot_stop_it_not_even_an_admin(monkeypatch):
    _names(monkeypatch)
    for user in ({"sub": "u2", "role": "user"}, {"sub": "a1", "role": "admin"}, {}):
        resp, stopped = _cancel(user, owners=None)     # even on an agent everyone may use
        assert resp.status == 404 and stopped == [], user
        assert _body(resp)["error"] == "not_found"


def test_not_once_the_agent_is_no_longer_theirs(monkeypatch):
    _names(monkeypatch)
    resp, stopped = _cancel({"sub": "u1", "role": "user"}, owners=["ben"])
    assert resp.status == 404 and stopped == []


def test_an_unknown_run_is_404(monkeypatch):
    _names(monkeypatch)
    resp, stopped = _cancel({"sub": "u1", "role": "user"}, runs={})
    assert resp.status == 404 and stopped == []

