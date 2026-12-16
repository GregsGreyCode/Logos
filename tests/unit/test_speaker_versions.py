"""Settings › Speaker › Versions (gateway/speaker_versions.py): Home Assistant's ``logos.speaker_versions`` read into
the page's answer, kept for a minute, the one service called, and only the speaker's household's admins."""
import asyncio
import io
import os
import json
import urllib.error

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import speaker_versions as sv
from tests.gateway.test_admin_capabilities import ANN, BOB, GARY, SAM, two  # noqa: F401 (two: the fixture)

KITCHEN, HALL = "assist_satellite.kitchen", "assist_satellite.hall"
UPDATE = "update.kitchen_logos_firmware"
RELEASE = "https://github.com/GregsGreyCode/logos-voice-pe/releases/tag/v0.7.0"


def kitchen(**over):
    u = {"entity_id": UPDATE, "state": "off", "available": False, "installing": False, "installed": "0.6.0",
         "latest": "0.6.0", "release_url": "https://github.com/GregsGreyCode/logos-voice-pe/releases/tag/v0.6.0"}
    u.update(over.pop("update", {}))
    return {"status": "ok", "logos_firmware": True, "project": "Logos.Voice PE", "version": "0.6.0",
            "esphome": "2026.11.0", "update": u, **over}


def answer(speakers, integration="0.6.0"):
    return {"changed_states": [], "service_response": {"integration": integration, "speakers": speakers}}


class Reply:
    def __init__(self, body):
        self.body = json.dumps(body).encode()

    def read(self):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    sv._cache.clear()
    yield tmp_path


@pytest.fixture
def ha(monkeypatch):
    """Home Assistant: what it answers (a body, or an HTTP status to fail with) and every URL asked."""
    from pathlib import Path
    cfg = Path(os.environ["XDG_CONFIG_HOME"]) / "logos"
    cfg.mkdir(parents=True, exist_ok=True)
    (cfg / "home-assistant").write_text("HA_URL=http://192.0.2.9:8123\nHA_TOKEN=secret-token\n")
    (cfg / "home-assistant").chmod(0o600)
    state = type("HA", (), {"reply": None, "status": None, "urls": [], "bodies": [], "file": cfg / "home-assistant"})()

    def urlopen(req, timeout=None):
        state.urls.append((req.get_method(), req.full_url))
        state.bodies.append(json.loads(req.data))
        if state.status:
            raise urllib.error.HTTPError(req.full_url, state.status, "x", {}, io.BytesIO(b""))
        return Reply(state.reply)
    monkeypatch.setattr(sv.urllib.request, "urlopen", urlopen)
    return state


def test_up_to_date(ha):
    ha.reply = answer({KITCHEN: kitchen()})
    out = sv.fetch(os.environ, [KITCHEN])
    assert out == {"state": "ok", "integration": "0.6.0", "speakers": [{
        "name": "Speaker", "status": "ok", "logos_firmware": True, "version": "0.6.0", "update_available": False,
        "installing": False, "latest": "0.6.0",
        "release_url": "https://github.com/GregsGreyCode/logos-voice-pe/releases/tag/v0.6.0"}]}
    assert ha.bodies == [{"entity_id": [KITCHEN]}]


def test_an_update_waiting_and_installing(ha):
    ha.reply = answer({KITCHEN: kitchen(update={"state": "on", "available": True, "latest": "0.7.0", "release_url": RELEASE}),
                       HALL: kitchen(update={"state": "on", "available": True, "installing": True, "latest": "0.7.0"})})
    a, b = sv.fetch(os.environ, [KITCHEN, HALL])["speakers"]
    assert (a["name"], b["name"]) == ("Speaker 1", "Speaker 2")
    assert a["update_available"] and not a["installing"] and a["latest"] == "0.7.0" and a["release_url"] == RELEASE
    assert b["installing"] and b["update_available"]


def test_official_firmware_unavailable_and_missing_fields(ha):
    ha.reply = answer({KITCHEN: {"status": "no_firmware", "logos_firmware": False}, HALL: {"status": "unavailable"}})
    a, b = sv.fetch(os.environ, [KITCHEN, HALL])["speakers"]
    assert a["status"] == "no_firmware" and a["logos_firmware"] is False and a["version"] is None and not a["update_available"]
    assert b["status"] == "unavailable" and b["version"] is None and b["latest"] is None and b["release_url"] is None
    ha.reply = answer({KITCHEN: {**kitchen(), "update": None}}, integration=None)           # no update entity, no integration version
    sv._cache.clear()
    out = sv.fetch(os.environ, [KITCHEN])
    assert out["state"] == "ok" and out["integration"] is None and out["speakers"][0]["version"] == "0.6.0"
    assert out["speakers"][0]["update_available"] is False
    ha.reply = answer({})                                                           # asked about, not answered
    sv._cache.clear()
    assert sv.fetch(os.environ, [KITCHEN])["speakers"][0]["status"] == "unavailable"


def test_only_a_github_release_link_is_passed_on(ha):
    ha.reply = answer({KITCHEN: kitchen(update={"available": True, "release_url": "https://evil.example/x"})})
    assert sv.fetch(os.environ, [KITCHEN])["speakers"][0]["release_url"] is None
    sv._cache.clear()
    ha.reply = answer({KITCHEN: kitchen(update={"available": True, "release_url": "javascript:alert(1)"})})
    assert sv.fetch(os.environ, [KITCHEN])["speakers"][0]["release_url"] is None


@pytest.mark.parametrize("status", [400, 404])
def test_an_integration_without_the_service_is_old(ha, status):
    ha.status = status
    out = sv.fetch(os.environ, [KITCHEN])
    assert out == {"state": "old_integration", "integration": None, "speakers": []}


def test_other_failures_are_an_error_and_not_kept(ha, caplog):
    ha.status = 500
    assert sv.fetch(os.environ, [KITCHEN])["state"] == "error"
    ha.status, ha.reply = None, answer({KITCHEN: kitchen()})
    assert sv.fetch(os.environ, [KITCHEN])["state"] == "ok"                                  # asked again at once
    assert "secret-token" not in caplog.text and "192.0.2.9" not in caplog.text and KITCHEN not in caplog.text


def test_a_reply_without_speakers_is_an_error(ha):
    ha.reply = {"service_response": {}}
    assert sv.fetch(os.environ, [KITCHEN])["state"] == "error"


def test_no_home_assistant_and_no_speakers(ha):
    assert sv.fetch(os.environ, [])["state"] == "no_speakers" and not ha.urls
    ha.file.unlink()
    assert sv.fetch(os.environ, [KITCHEN]) == {"state": "no_home_assistant", "integration": None, "speakers": []}
    assert not ha.urls


def test_kept_for_a_minute_and_fresh_asks_again(ha):
    ha.reply = answer({KITCHEN: kitchen()})
    t = [1000.0]
    sv.fetch(os.environ, [KITCHEN], clock=lambda: t[0])
    t[0] += 59
    sv.fetch(os.environ, [KITCHEN], clock=lambda: t[0])
    assert len(ha.urls) == 1
    sv.fetch(os.environ, [KITCHEN], fresh=True, clock=lambda: t[0])
    assert len(ha.urls) == 2
    t[0] += 61
    sv.fetch(os.environ, [KITCHEN], clock=lambda: t[0])
    assert len(ha.urls) == 3
    sv.fetch(os.environ, [KITCHEN, HALL], clock=lambda: t[0])                                # another set of speakers
    assert len(ha.urls) == 4


def test_only_the_one_service_is_asked(ha):
    ha.reply = answer({KITCHEN: kitchen()})
    sv.fetch(os.environ, [KITCHEN])
    assert ha.urls == [("POST", "http://192.0.2.9:8123/api/services/logos/speaker_versions?return_response")]


# ── the route ───────────────────────────────────────────────────────────────────────────────

def get(user, ha, path=sv.PATH):
    @web.middleware
    async def signed_in(request, handler):
        request["current_user"] = {"sub": user["id"], "role": user["role"]}
        return await handler(request)

    async def go():
        app = web.Application(middlewares=[signed_in])
        sv.register(app)
        async with TestClient(TestServer(app)) as c:
            r = await c.get(path)
            return r.status, await r.json()
    return asyncio.run(go())


@pytest.fixture
def one(two, monkeypatch):
    from gateway import timers_api
    monkeypatch.setattr(timers_api, "speaker_conf", lambda env: {"entity": KITCHEN, "speakers": {}, "sound": "", "ring": "both"})


def test_only_the_speakers_household_admins_and_whoever_manages_logos(one, ha):
    ha.reply = answer({KITCHEN: kitchen()})
    for user in (BOB, SAM):                                 # a member; another household's admin
        assert get(user, ha)[0] == 403, user
    assert not ha.urls
    for user in (ANN, GARY):
        s, out = get(user, ha, sv.PATH + "?fresh=1")
        assert s == 200 and out["state"] == "ok" and out["speakers"][0]["version"] == "0.6.0", user
    assert KITCHEN not in json.dumps(out) and UPDATE not in json.dumps(out)           # no entity id to the browser


def test_the_route_is_in_the_admin_list():
    from gateway.auth import rbac
    assert "GET /api/v2/voice/speaker-versions" in rbac.ADMIN["voice_tuning"].routes
