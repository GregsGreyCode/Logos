"""POST /api/v2/home/lights with a colour (Home's Lights widget, 4 Dec): checked before the house service is asked."""
import asyncio

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import dashboard_api, home


@pytest.fixture
def post(monkeypatch):
    sent = []

    async def visible(request, username):
        return {"household": {}}
    monkeypatch.setattr(dashboard_api, "_visible_agents", visible)
    monkeypatch.setattr(dashboard_api, "_user", lambda request: {"username": "alex"})
    monkeypatch.setattr(home, "house_agent", lambda agents, username: "household")
    monkeypatch.setattr(dashboard_api.agent_chat, "runtime_of", lambda backend: object())
    from gateway import households
    monkeypatch.setattr(households, "ha_ready", lambda env: True)
    monkeypatch.setattr(home, "lights", lambda runtime, name: {"rooms": [{"room": "Kitchen", "on": 1, "of": 1}]})

    def set_lights(runtime, name, targets, on, post=None, brightness=None, rgb=None, kelvin=None):
        sent.append({"targets": targets, "on": on, "brightness": brightness, "rgb": rgb, "kelvin": kelvin})
        return {"error": "house_unavailable", "message": "None of those lights can change colour."} \
            if targets == ["Hall"] else {"done": "on"}
    monkeypatch.setattr(home, "set_lights", set_lights)

    def go(body):
        async def flow():
            app = web.Application()
            app.router.add_post("/api/v2/home/lights", dashboard_api.handle_home_lights)
            async with TestClient(TestServer(app)) as client:
                r = await client.post("/api/v2/home/lights", json=body)
                return r.status, await r.json()
        return asyncio.run(flow())
    go.sent = sent
    return go


def test_a_colour_or_a_white_is_passed_on(post):
    assert post({"targets": ["Kitchen"], "on": True, "rgb": [255, 120, 0]})[0] == 200
    assert post.sent[-1] == {"targets": ["Kitchen"], "on": True, "brightness": None, "rgb": [255, 120, 0], "kelvin": None}
    assert post({"targets": ["Kitchen"], "on": True, "kelvin": 2700, "brightness": 50})[0] == 200
    assert post.sent[-1] == {"targets": ["Kitchen"], "on": True, "brightness": 50, "rgb": None, "kelvin": 2700}
    assert post({"targets": ["Kitchen"], "on": False})[0] == 200                  # switching is as before
    assert post.sent[-1]["rgb"] is None and post.sent[-1]["kelvin"] is None


@pytest.mark.parametrize("extra", [
    {"rgb": [256, 0, 0]}, {"rgb": [-1, 0, 0]}, {"rgb": [1, 2]}, {"rgb": [1, 2, 3, 4]}, {"rgb": "red"},
    {"rgb": [1.5, 2, 3]}, {"rgb": [True, 0, 0]}, {"rgb": None, "kelvin": 1999}, {"kelvin": 6501}, {"kelvin": "warm"},
    {"kelvin": True}, {"rgb": [1, 2, 3], "kelvin": 3000}])
def test_a_bad_colour_is_refused_and_nothing_is_sent(post, extra):
    status, out = post({"targets": ["Kitchen"], "on": True, **extra})
    assert status == 400 and out["error"] == "bad_request" and post.sent == []


def test_a_colour_with_off_is_refused(post):
    assert post({"targets": ["Kitchen"], "on": False, "rgb": [255, 0, 0]})[0] == 400
    assert post({"targets": ["Kitchen"], "on": False, "kelvin": 3000})[0] == 400
    assert post.sent == []


def test_the_house_services_refusal_comes_back_in_its_words(post):
    status, out = post({"targets": ["Hall"], "on": True, "rgb": [255, 0, 0]})
    assert status == 502 and out["message"] == "None of those lights can change colour."


def test_without_home_assistant_home_is_told_so(post, monkeypatch):
    """12 Dec (a clean install without Home Assistant): Home said "No agent here can work the lights". Now the
    answer says Home Assistant is not set up here, and nothing is sent."""
    from gateway import households
    monkeypatch.setattr(households, "ha_ready", lambda env: False)
    status, out = post({"targets": ["Kitchen"], "on": True})
    assert status == 200 and out == {"error": "no_ha"} and post.sent == []
