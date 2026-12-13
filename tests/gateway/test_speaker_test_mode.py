"""Settings › Speaker › Tests, 13 Dec: wake word test mode switched on and off from the page (gateway/wake_test_mode.py),
what it heard read from the container's memory, and the kept recordings to listen to (gateway/speaker_clips.py).

Only the speaker's household's admins and whoever manages Logos (rbac ``voice_tuning``); changes need the CSRF pair;
``test.json`` as gateway/wake.py reads it; a container that does not answer is a clear message, never an error page;
nothing heard is written anywhere."""
import asyncio
import json
import logging
import os
import time

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import speaker_clips, speaker_tests, wake, wake_host, wake_test_mode as tm
from tests.gateway.test_admin_capabilities import ANN, BOB, GARY, SAM, two  # noqa: F401 (two: the fixture)

ROWS = "\n".join(json.dumps(r) for r in (
    {"at": "10:00:01", "t": 1000.0, "s": 1.2, "loud": -12.3, "room": -48.0, "raise": False, "fixed": 0, "heard": "hey juno what time is it",
     "first": ["hey_juno"], "willing": ["hey_juno"], "wake": "hey_juno"},
    {"at": "10:00:09", "t": 1008.0, "s": 0.6, "loud": -30.0, "room": -48.0, "raise": False, "fixed": 0, "heard": "alexis",
     "first": [], "willing": ["alexa"], "wake": None},
)) + "\n"


@pytest.fixture
def speaker(two, monkeypatch):
    """The wake words set up (the speaker file, the state folder with names.json); reading the rows faked."""
    conf = wake_host.config_dir(os.environ)
    conf.mkdir(parents=True, exist_ok=True)
    (conf / "speaker").write_text("TTS_BIND=192.0.2.20\nWAKE_PORT=10400\n")
    state = wake_host.state_dir()
    state.mkdir(parents=True, exist_ok=True)
    (state / "names.json").write_text(json.dumps({"phrases": [{"phrase": "Hey Juno", "agent": "ann"},
                                                              {"phrase": "Alexa", "agent": "household"}]}))
    calls = []
    monkeypatch.setattr(tm, "_docker_read", lambda: calls.append(1) or ROWS)
    return type("S", (), {"state": state, "calls": calls})


def call(user, method, path, body=None, csrf=True):
    @web.middleware
    async def signed_in(request, handler):
        request["current_user"] = {"sub": user["id"], "role": user["role"]}
        return await handler(request)

    async def go():
        app = web.Application(middlewares=[signed_in])
        speaker_tests.register(app)
        async with TestClient(TestServer(app)) as c:
            headers = {"X-CSRF-Token": "t", "Cookie": "csrf_token=t"} if csrf else {}
            r = await c.request(method, path, json=body, headers=headers)
            ctype = r.headers.get("Content-Type", "")
            data = await r.json() if "json" in ctype else await r.read()
            return r.status, data
    return asyncio.run(go())


# ── test mode ───────────────────────────────────────────────────────────────────────────────

def test_on_for_30_minutes_as_the_wake_service_reads_it_then_off(speaker):
    s, out = call(ANN, "GET", tm.PATH)
    assert s == 200 and out["set_up"] and not out["on"] and out["rows"] == [] and not speaker.calls   # off: no docker
    before = time.time()
    s, out = call(ANN, "POST", tm.PATH, {"on": True})
    assert s == 200 and out["on"] and out["minutes"] == 30
    data = json.loads((speaker.state / "test.json").read_text())
    assert before + 1799 <= data["until"] <= time.time() + 1801 and out["until"] == data["until"]
    assert wake.test_mode(str(speaker.state / "test.json"))                    # what the container itself reads
    assert oct((speaker.state / "test.json").stat().st_mode & 0o777) == "0o600"
    s, out = call(ANN, "POST", tm.PATH, {"on": False})
    assert s == 200 and not out["on"] and not (speaker.state / "test.json").exists()
    assert not wake.test_mode(str(speaker.state / "test.json"))


def test_a_gain_set_by_hand_is_kept_and_a_past_until_is_off(speaker):
    (speaker.state / "test.json").write_text(json.dumps({"until": time.time() - 5, "fixed": 18}))
    assert call(ANN, "GET", tm.PATH)[1]["on"] is False
    call(ANN, "POST", tm.PATH, {"on": True})
    data = json.loads((speaker.state / "test.json").read_text())
    assert data["fixed"] == 18 and data["until"] > time.time()
    call(ANN, "POST", tm.PATH, {"on": False})
    data = json.loads((speaker.state / "test.json").read_text())
    assert data == {"fixed": 18, "until": 0} and not wake.test_mode(str(speaker.state / "test.json"))


def test_what_it_heard_newest_first_with_the_names_as_said(speaker, caplog):
    caplog.set_level(logging.DEBUG)
    call(ANN, "POST", tm.PATH, {"on": True})
    s, out = call(ANN, "GET", tm.PATH)
    assert s == 200 and out["problem"] == ""
    assert [r["heard"] for r in out["rows"]] == ["alexis", "hey juno what time is it"]
    newest, oldest = out["rows"]
    assert oldest["wake"] == "Hey Juno" and oldest["wake_by"] == "spotter" and oldest["spotter"] == ["Hey Juno"]
    assert newest["wake"] is None and newest["second"] == ["Alexa"] and newest["t"] == 1008.0 and newest["s"] == 0.6
    assert "alexis" not in caplog.text and "what time" not in caplog.text          # never logged
    assert call(ANN, "GET", tm.PATH + "?rows=0")[1]["rows"] == []                   # the Models card: no docker


def test_a_container_that_does_not_answer_is_a_clear_message(speaker, monkeypatch):
    call(ANN, "POST", tm.PATH, {"on": True})

    def down():
        raise tm.ReadError("exit 1")
    monkeypatch.setattr(tm, "_docker_read", down)
    s, out = call(ANN, "GET", tm.PATH)
    assert s == 200 and out["on"] and out["rows"] == [] and out["problem"] == tm.UNREACHABLE


def test_reading_the_rows_skips_the_nothing_line_and_bad_lines():
    assert tm.read_rows(lambda: "(nothing: test mode is off, or nothing was heard yet)\n") == []
    assert tm.read_rows(lambda: '{"s": 1}\nnot json\n{broken\n') == [{"s": 1}]


def test_not_set_up_is_said_and_cannot_be_switched_on(two):
    s, out = call(ANN, "GET", tm.PATH)
    assert s == 200 and out["set_up"] is False and out["on"] is False
    s, out = call(ANN, "POST", tm.PATH, {"on": True})
    assert s == 409 and out["error"] == "not_set_up"


def test_only_the_speakers_household_admins_and_csrf(speaker):
    for user in (BOB, SAM):                                  # a member; another household's admin
        assert call(user, "GET", tm.PATH)[0] == 403, user
        assert call(user, "POST", tm.PATH, {"on": True})[0] == 403, user
    assert not (speaker.state / "test.json").exists() and not speaker.calls
    assert call(GARY, "GET", tm.PATH)[0] == 200                # whoever manages Logos
    s, out = call(ANN, "POST", tm.PATH, {"on": True}, csrf=False)
    assert s == 403 and "csrf" in json.dumps(out) and not (speaker.state / "test.json").exists()
    assert call(ANN, "POST", tm.PATH, {"on": "yes"})[0] == 400


# ── the kept recordings ─────────────────────────────────────────────────────────────────────

def _wav(folder, stem, meta):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{stem}.wav").write_bytes(b"RIFF" + stem.encode())
    (folder / f"{stem}.json").write_text(json.dumps(meta))


def test_kept_recordings_listed_played_and_deleted_one_by_one(speaker):
    clips = speaker_tests.wake_clips_dir()
    _wav(clips, "100000-001", {"how": "second check turned it down", "phrase": "Alexa", "heard": "alexis", "seconds": 2.0})
    _wav(clips, "100500-002", {"how": "spotter", "at_ms": 7310, "heard": "hey juno", "seconds": 2.0})
    os.utime(clips / "100000-001.wav", (1000, 1000))
    s, out = call(ANN, "GET", "/api/v2/speaker/tests/clips")
    assert s == 200 and [c["id"] for c in out["clips"]] == ["w-100500-002", "w-100000-001"] and out["problem"] == ""
    assert out["clips"][1] == {"id": "w-100000-001", "source": "wake", "t": 1000, "seconds": 2.0, "heard": "alexis",
                               "phrase": "Alexa", "how": "second check turned it down"}
    s, body = call(ANN, "GET", "/api/v2/speaker/tests/clips/w-100000-001/audio")
    assert s == 200 and body == b"RIFF100000-001"
    for bad in ("w-..%2Fnames", "x-100000-001", "w-100000-01"):
        assert call(ANN, "GET", f"/api/v2/speaker/tests/clips/{bad}/audio")[0] == 404, bad
    assert call(BOB, "GET", "/api/v2/speaker/tests/clips/w-100000-001/audio")[0] == 403
    assert call(SAM, "GET", "/api/v2/speaker/tests/clips")[0] == 403
    assert call(ANN, "DELETE", "/api/v2/speaker/tests/clips/w-100000-001", csrf=False)[0] == 403
    s, out = call(ANN, "DELETE", "/api/v2/speaker/tests/clips/w-100000-001")
    assert s == 200 and [c["id"] for c in out["clips"]] == ["w-100500-002"]
    assert not (clips / "100000-001.wav").exists() and not (clips / "100000-001.json").exists()
    assert call(ANN, "DELETE", "/api/v2/speaker/tests/clips/w-100000-001")[0] == 404


def test_speech_to_texts_recordings_come_through_its_own_door(speaker, monkeypatch):
    monkeypatch.setattr(speaker_clips, "_stt_on", lambda env=None: True)
    asked = []

    def stt(path, env=None, method="GET", timeout=4.0):
        asked.append((method, path))
        if path == "/clips/list":
            return json.dumps({"clips": [{"id": "110000-500", "t": 2000.0, "seconds": 3.1, "speech": 2.2},
                                         {"id": "../x", "t": 1.0}]}).encode()
        if path.startswith("/clips/audio"):
            return b"RIFFstt"
        return b'{"deleted": 1}'
    monkeypatch.setattr(speaker_clips, "_stt", stt)
    out = call(ANN, "GET", "/api/v2/speaker/tests/clips")[1]
    assert out["clips"] == [{"id": "s-110000-500", "source": "stt", "t": 2000.0, "seconds": 3.1, "heard": None, "phrase": None, "how": None}]
    assert call(ANN, "GET", "/api/v2/speaker/tests/clips/s-110000-500/audio")[1] == b"RIFFstt"
    assert call(ANN, "DELETE", "/api/v2/speaker/tests/clips/s-110000-500")[0] == 200
    assert ("POST", "/clips/delete?id=110000-500") in asked

    def down(*a, **k):
        raise speaker_clips.Unreachable("URLError")
    monkeypatch.setattr(speaker_clips, "_stt", down)
    s, out = call(ANN, "GET", "/api/v2/speaker/tests/clips")
    assert s == 200 and out["clips"] == [] and "did not answer" in out["problem"]


def test_the_stt_container_lists_serves_and_deletes_one(tmp_path):
    from gateway import stt
    folder = str(tmp_path / "clips")
    assert stt.keep_clip(b"\0\0" * 160, (16000, 2, 1), {"seconds": 0.01, "speech": 0.0}, folder=folder)
    listed = stt.clip_list(folder)
    assert len(listed) == 1 and listed[0]["seconds"] == 0.01 and listed[0]["t"] > 0
    stem = listed[0]["id"]
    assert stt.clip_audio(stem, folder)[:4] == b"RIFF" and stt.clip_audio("../etc", folder) is None
    assert stt.drop_clip("../x", folder) == 0 and stt.drop_clip(stem, folder) == 1 and stt.clip_list(folder) == []
