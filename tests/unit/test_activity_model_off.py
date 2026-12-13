"""The logo's "working" while the AI computer is off (12 Dec): an unanswered message waits, it is not worked on."""
import asyncio
import json

from gateway import dashboard_api as d


class _Req:
    def __init__(self):
        self.app = {"agent_links": object(), "sandbox_backend": None}


def _run(monkeypatch, up, held=None):
    monkeypatch.setattr(d, "_user", lambda r: {"username": "gary"})

    async def visible(r, u):
        return {"gary": {"definition": {}}}

    async def server_up(r, definition):
        return up

    async def testing(app):
        return held

    async def busy(client, now):
        return True                      # the last message is the person's: it owes a reply

    monkeypatch.setattr(d, "_visible_agents", visible)
    monkeypatch.setattr(d, "model_server_up", server_up)
    monkeypatch.setattr(d, "testing_until", testing)
    monkeypatch.setattr(d, "agent_is_working", busy)
    resp = asyncio.run(d.handle_activity(_Req()))
    return json.loads(resp.body)


def test_off_or_held_means_nobody_is_working(monkeypatch):
    assert _run(monkeypatch, False)["working"] == []
    assert _run(monkeypatch, True, held=4102444800)["working"] == []
