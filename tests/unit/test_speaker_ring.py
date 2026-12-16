"""The house speakers' LED ring (16 Dec): each agent's colour, the map of wake words to colours, "the model cannot
answer", and the converse answer's ``colour`` and ``guest`` (gateway/speaker_ring.py)."""
from __future__ import annotations

import asyncio
import json
import logging

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import presence, speaker_ring as sr
from gateway import speaker_timers as st
from gateway import timers_api as api
from gateway import tts
from gateway import voice_converse as vc
from gateway import voice_id
from tests.unit.test_speaker_retry import Runs
from tests.unit.test_speaker_short import HOME, ask, lines_of, said
from tests.unit.test_voice_converse import ev

KITCHEN, HALL = "assist_satellite.kitchen", "assist_satellite.hall"
DEFS = {"household": {"speaker_name": "Home"},
        "juno": {"speaker_name": "Juno", "speaker_wake": {"Hey Juno": 0.3, "Juno": 0.4}},
        "sam": {"speaker_name": "Sam"},                       # no colour picked
        "gary": {"speaker_name": "Gary"}, "bela": {"speaker_name": "Gary"},      # one name, two agents
        "tester": {"speaker_name": "Tester", "dashboard": False}}
COLOURS = {"household": "#ff8000", "juno": "#0000ff", "gary": "#00ff00", "bela": "#ff0000", "tester": "#123456"}


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.delenv("LOGOS_VOICE_AGENT", raising=False)
    monkeypatch.delenv(vc.STREAM_ENV, raising=False)
    monkeypatch.setattr(sr, "agent_colours", lambda: dict(COLOURS))
    from gateway import speaker_tests
    speaker_tests.save("firm_second_try", False)

    async def at_home(username, env=None, clock=None):
        return True
    monkeypatch.setattr(presence, "at_home", at_home)
    vc._chains.clear()
    yield tmp_path
    vc._chains.clear()


def _switch(tmp_path, value):
    d = tmp_path / "logos"
    d.mkdir(exist_ok=True)
    (d / "speaker").write_text(f"SPEAKER_RING={value}\n")


# ── colours ──────────────────────────────────────────────────────────────────────────────────

def test_the_web_colour_is_the_ring_colour():
    assert sr.rgb("#ff8000") == [255, 128, 0] and sr.rgb("#00FF7F") == [0, 255, 127]
    assert sr.rgb("#010101") == [1, 1, 1] and sr.rgb("#fefefe") == [254, 254, 254]     # sent as they are
    assert sr.rgb("#000000") is None and sr.rgb("") is None and sr.rgb("red") is None and sr.rgb(None) is None
    assert sr.colour_of("household") == [255, 128, 0] and sr.colour_of("sam") is None


def test_the_map_has_every_name_of_each_agent_with_a_colour():
    got = sr.colour_map(DEFS, COLOURS)
    assert got == {"Hey Juno": [0, 0, 255], "Juno": [0, 0, 255],        # "juno", the agent's own name, is the same name
                   "Hey Home": [255, 128, 0], "Home": [255, 128, 0], "household": [255, 128, 0],
                   "bela": [255, 0, 0]}
    # Sam has no colour; "Gary" is claimed by two agents, so by neither; the model tests' agent is not the house's
    assert not any(k.lower() in ("sam", "tester", "hey gary", "gary") for k in got)
    assert "Gary" in sr.colour_map({"gary": {"speaker_name": "Gary"}}, COLOURS)


# ── pushing ──────────────────────────────────────────────────────────────────────────────────

class HA:
    def __init__(self, answer=None):
        self.calls = []
        self.answer = answer or (lambda entities: {e: "ok" for e in entities})

    def __call__(self, env, entities, fields):
        self.calls.append((list(entities), dict(fields)))
        out = self.answer(entities)
        if isinstance(out, Exception):
            raise out
        return out


def _pusher(monkeypatch, ha, speakers=None, defs=None, colours=None):
    box = {"defs": defs if defs is not None else DEFS, "colours": colours if colours is not None else dict(COLOURS)}
    conf = {"entity": KITCHEN, "speakers": speakers if speakers is not None else {"pe2": HALL}, "sound": "", "ring": "both"}
    monkeypatch.setattr(api, "speaker_conf", lambda env: dict(conf))
    app = {"speaker_ring_call": ha}
    clock = type("C", (), {"t": 1000.0, "__call__": lambda self: self.t})()
    p = sr.Pusher(app, clock=clock)

    async def definitions():
        return box["defs"]

    async def colours():
        return dict(box["colours"])
    p.definitions, p.colours = definitions, colours
    app["speaker_ring"] = p
    return app, p, clock, box


def kinds(ha):
    return [("colours" if "colours" in f else "colour" if "colour" in f else "model") for _, f in ha.calls]


def test_at_start_the_map_then_each_speakers_colour_and_nothing_again(monkeypatch):
    ha = HA()
    app, p, clock, box = _pusher(monkeypatch, ha)

    async def run():
        first = await p.push()
        await p.push()
        return first
    first = asyncio.run(run())
    assert kinds(ha) == ["colours", "colour"] and first == {HALL: "ok", KITCHEN: "ok"}
    assert ha.calls[0][0] == [] and ha.calls[0][1]["colours"]["Hey Juno"] == [0, 0, 255]
    assert ha.calls[1] == ([HALL, KITCHEN], {"colour": [255, 128, 0]})        # the household agent's, as no other answers


def test_a_changed_colour_or_name_is_pushed_and_a_burst_is_one_call(tmp_path, monkeypatch):
    ha = HA()
    app, p, clock, box = _pusher(monkeypatch, ha)
    monkeypatch.setattr(sr, "DEBOUNCE_S", 0.01)

    async def run():
        task = asyncio.ensure_future(p.run())
        await asyncio.sleep(0.15)
        n0 = len(ha.calls)
        box["colours"]["juno"] = "#00ffff"
        box["colours"]["household"] = "#ffffff"
        box["defs"] = {**DEFS, "juno": {"speaker_name": "Juno Two"}}
        for _ in range(5):                                       # a burst of changes
            p.poke()
        await asyncio.sleep(0.2)
        task.cancel()
        return n0
    n0 = asyncio.run(run())
    assert n0 == 2
    assert kinds(ha)[n0:] == ["colours", "colour"]               # one map, one colour: not ten calls
    assert ha.calls[n0][1]["colours"]["Hey Juno Two"] == [0, 255, 255] and "Hey Juno" not in ha.calls[n0][1]["colours"]
    assert ha.calls[n0 + 1][1] == {"colour": [255, 255, 255]}


def test_the_rescan_finds_a_change_made_anywhere(monkeypatch):
    ha = HA()
    app, p, clock, box = _pusher(monkeypatch, ha)
    monkeypatch.setattr(sr, "DEBOUNCE_S", 0.01)
    monkeypatch.setattr(sr, "RESCAN_S", 0.1)

    async def run():
        task = asyncio.ensure_future(p.run())
        await asyncio.sleep(0.05)
        box["colours"]["juno"] = "#00ffff"
        await asyncio.sleep(0.4)
        task.cancel()
    asyncio.run(run())
    assert kinds(ha) == ["colours", "colour", "colours"]


def test_no_colour_picked_pushes_no_colour_and_an_empty_map_is_not_sent(monkeypatch):
    ha = HA()
    app, p, clock, box = _pusher(monkeypatch, ha, colours={})
    asyncio.run(p.push())
    assert ha.calls == []


def test_after_home_assistant_returns_the_map_then_the_colour_then_model_off(monkeypatch):
    ha = HA()
    app, p, clock, box = _pusher(monkeypatch, ha)

    async def run():
        await p.push()
        p.model_seen(True)
        clock.t += 61
        p.model_seen(True)
        await p.push()                                          # told: model off
        ha.calls.clear()
        p.poke(force=True)
        await p.push()
    asyncio.run(run())
    assert kinds(ha) == ["colours", "colour", "model"] and ha.calls[2] == ([HALL, KITCHEN], {"model": False})


def test_after_home_assistant_returns_a_model_that_is_on_is_not_mentioned(monkeypatch):
    ha = HA()
    app, p, clock, box = _pusher(monkeypatch, ha)

    async def run():
        p.model_seen(False)
        await p.push()
        ha.calls.clear()
        p.poke(force=True)
        await p.push()
    asyncio.run(run())
    assert kinds(ha) == ["colours", "colour"]


def test_the_model_is_red_only_after_a_minute_off_and_back_at_the_first_sight_on(monkeypatch):
    ha = HA()
    app, p, clock, box = _pusher(monkeypatch, ha)

    async def run():
        await p.push()
        ha.calls.clear()
        p.model_seen(True)                                      # a reload: seen off once ...
        clock.t += 40
        p.model_seen(False)                                     # ... and on again
        await p.push()
        a = len(ha.calls)
        p.model_seen(True)
        clock.t += 60
        p.model_seen(True)                                      # off for a minute
        await p.push()
        b = list(ha.calls)
        p.model_seen(True)
        clock.t += 60
        p.model_seen(True)                                      # still off: not said again
        await p.push()
        c = len(ha.calls)
        p.model_seen(False)
        await p.push()
        return a, b, c
    a, b, c = asyncio.run(run())
    assert a == 0
    assert b == [([HALL, KITCHEN], {"model": False})] and c == 1
    assert ha.calls[-1] == ([HALL, KITCHEN], {"model": True}) and len(ha.calls) == 2


def test_a_model_never_seen_is_not_said_to_be_off_or_on(monkeypatch):
    ha = HA()
    app, p, clock, box = _pusher(monkeypatch, ha)
    asyncio.run(p.push())
    assert "model" not in "".join(kinds(ha))


def test_an_older_integration_is_noted_once_and_not_asked_in_a_loop(monkeypatch, caplog):
    caplog.set_level(logging.INFO)
    ha = HA(lambda entities: sr.NoIntegration("answer 400"))
    app, p, clock, box = _pusher(monkeypatch, ha)

    async def run():
        a = await p.push()
        p.poke()
        b = await p.push()
        p.model_seen(True)
        clock.t += 100
        p.model_seen(True)
        c = await p.push()
        clock.t += sr.NO_INTEGRATION_S + 1
        d = await p.push()                                      # asked again, quietly
        return a, b, c, d
    a, b, c, d = asyncio.run(run())
    assert a == b == c == d == {HALL: "no_integration", KITCHEN: "no_integration"}
    assert len(ha.calls) == 2
    assert caplog.text.count("no logos.speaker_ring") == 1 and "0.5.0" in caplog.text
    assert "Juno" not in caplog.text and HALL not in caplog.text and KITCHEN not in caplog.text


def test_a_speaker_without_the_firmware_is_noted_once_and_not_retried(monkeypatch, caplog):
    caplog.set_level(logging.INFO)
    ha = HA(lambda entities: {e: ("no_firmware" if e == HALL else "ok") for e in entities})
    app, p, clock, box = _pusher(monkeypatch, ha)

    async def run():
        a = await p.push()
        await p.push()
        box["colours"]["juno"] = "#00ffff"
        await p.push()
        return a
    a = asyncio.run(run())
    assert a == {HALL: "no_firmware", KITCHEN: "ok"}
    assert caplog.text.count("take the ring") == 1 and "(no_firmware)" in caplog.text
    assert "Juno" not in caplog.text and HALL not in caplog.text and KITCHEN not in caplog.text and "#" not in caplog.text


def test_home_assistant_unreachable_is_tried_again_in_order(monkeypatch):
    ha = HA(lambda entities: OSError("down"))
    app, p, clock, box = _pusher(monkeypatch, ha)

    async def run():
        a = await p.push()
        ha.answer = lambda entities: {e: "ok" for e in entities}
        b = await p.push()
        return a, b
    a, b = asyncio.run(run())
    assert a == {HALL: "unreachable", KITCHEN: "unreachable"} and b == {HALL: "ok", KITCHEN: "ok"}
    assert kinds(ha) == ["colours", "colours", "colour"] and p.failed is False


def test_switched_off_nothing_is_pushed(tmp_path, monkeypatch):
    _switch(tmp_path, "off")
    ha = HA()
    app, p, clock, box = _pusher(monkeypatch, ha)
    p.model_seen(True)
    clock.t += 100
    p.model_seen(True)
    asyncio.run(p.push(force=True))
    assert ha.calls == [] and sr.enabled() is False
    _switch(tmp_path, "on")
    assert sr.enabled() is True


def test_the_integration_telling_logos_pushes_the_ring_again(monkeypatch, tmp_path):
    from tests.unit.test_timers import svc
    t, clock = svc(tmp_path)
    ha = HA()
    monkeypatch.setattr(api, "speaker_conf", lambda env: {"entity": KITCHEN, "speakers": {}, "sound": "", "ring": "both"})
    a = web.Application()
    a["timers"] = t
    a["speaker_timers_call"] = lambda env, entities, body: {e: "ok" for e in entities}
    a["speaker_ring_call"] = ha
    st.register(a)
    pusher = a["speaker_ring"] = sr.Pusher(a)
    sr.register(a)

    async def definitions():
        return DEFS
    pusher.definitions = definitions

    async def run():
        async with TestClient(TestServer(a)) as c:
            await asyncio.sleep(0.6)
            n = len(ha.calls)
            await c.post(st.SYNC_PATH, json={}, headers={"Authorization": f"Bearer {vc.token()}"})
            await asyncio.sleep(0.6)
            return n, len(ha.calls)
    n, after = asyncio.run(run())
    assert after == n + 2                                       # the map and the colour, again


# ── the converse answer ──────────────────────────────────────────────────────────────────────

def _who(monkeypatch, state, username=None):
    async def identify(app, text):
        return voice_id.Who(state, username=username, name=(username or "").title())
    monkeypatch.setattr(vc.voice_id, "identify", identify)


def test_a_plain_answer_has_the_agents_colour_and_no_guest_when_nobody_has_a_voice_print():
    _, out = ask([[ev("run_completed", "Kitchen lights off.")]], "turn the kitchen lights off")
    assert out["colour"] == [255, 128, 0] and "guest" not in out and said(out) == "Kitchen lights off."


def test_a_voice_that_is_not_known_is_a_guest_but_not_sure_is_not(monkeypatch):
    _who(monkeypatch, voice_id.vp.OTHER)
    _, out = ask([[ev("run_completed", "Kitchen lights off.")]], "turn the kitchen lights off")
    assert out["guest"] is True and out["colour"] == [255, 128, 0]
    vc._chains.clear()
    _who(monkeypatch, voice_id.vp.UNSURE)
    _, out = ask([[ev("run_completed", "Kitchen lights off.")]], "turn the kitchen lights off")
    assert "guest" not in out
    vc._chains.clear()
    _who(monkeypatch, voice_id.vp.ME, "alex")
    _, out = ask([[ev("run_completed", "Kitchen lights off.")]], "turn the kitchen lights off")
    assert "guest" not in out and out["colour"] == [255, 128, 0]


def test_an_agent_with_no_colour_sends_none(monkeypatch):
    monkeypatch.setattr(sr, "agent_colours", lambda: {})
    _, out = ask([[ev("run_completed", "Kitchen lights off.")]], "turn the kitchen lights off")
    assert "colour" not in out and "guest" not in out


def test_a_streamed_answer_has_them_on_its_first_line_before_the_words(monkeypatch):
    monkeypatch.setenv(vc.STREAM_ENV, "1")
    _who(monkeypatch, voice_id.vp.OTHER)
    _, text = ask([[ev("token", "The hall light is on. "), ev("token", "The bins go out tonight."),
                    ev("run_completed", "The hall light is on. The bins go out tonight.")]],
                  "is the hall light on", body={"stream": True}, raw=True)
    lines = lines_of(text)
    first = lines[0]
    assert first["type"] == "speech" and first["colour"] == [255, 128, 0] and first["guest"] is True
    assert all("colour" not in x for x in lines[1:-1])


def test_a_streamed_answer_with_no_speech_before_the_end_has_them_on_the_end_line(monkeypatch):
    monkeypatch.setenv(vc.STREAM_ENV, "1")
    _, text = ask([[ev("run_completed", "Kitchen lights off.")]], "turn the kitchen lights off",
                  body={"stream": True}, raw=True)
    lines = lines_of(text)
    assert lines[0].get("colour") == [255, 128, 0]
    assert [i for i, x in enumerate(lines) if "colour" in x][0] == 0 or lines[-1]["type"] == "end"


def test_switched_off_the_answer_has_neither(tmp_path, monkeypatch):
    _switch(tmp_path, "off")
    _who(monkeypatch, voice_id.vp.OTHER)
    _, out = ask([[ev("run_completed", "Kitchen lights off.")]], "turn the kitchen lights off")
    assert "colour" not in out and "guest" not in out and said(out) == "Kitchen lights off."
