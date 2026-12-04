"""Logos's timers on the speakers (3 Dec: "make Logos the only timer system. I don't want HA [timers], but I want
to keep the speed of the local agent"): gateway/speaker_timers.py (the LED ring, ringing on the speakers themselves),
its part in gateway/timers_api.py (the ringing) and gateway/speaker_button.py (``ring_ended``), and the wordings Home
Assistant's own local timer intents understood, which Logos now has to (gateway/timers.py)."""
from __future__ import annotations

import asyncio
import logging

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import speaker_timers as st
from gateway import timers as tm
from gateway import timers_api as api
from gateway import tts
from gateway import voice_converse as vc
from tests.unit.test_timers import svc

KITCHEN, HALL = "assist_satellite.kitchen", "assist_satellite.hall"


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    yield tmp_path


# ── the words Home Assistant's timers understood ─────────────────────────────────────────────

@pytest.mark.parametrize("text, action, seconds, label", [
    # set
    ("set a timer for 5 minutes", "set", 300, ""),
    ("5 minute timer", "set", 300, ""),
    ("timer for 5 minutes", "set", 300, ""),
    ("set a 5 minute timer called pasta", "set", 300, "pasta"),
    ("set a 5 minute timer named pasta", "set", 300, "pasta"),
    ("set a timer named pizza for 10 minutes", "set", 600, "pizza"),
    ("start a timer called pizza for 10 minutes", "set", 600, "pizza"),
    ("set timer 10 minutes", "set", 600, ""),
    ("mets un minuteur de 5 minutes", "set", 300, ""),
    ("lance un minuteur de 10 minutes appelé pâtes", "set", 600, "pates"),
    ("mets un minuteur pâtes de 10 minutes", "set", 600, "pates"),          # was named "pâtes de"
    ("règle un minuteur de 5 minutes", "set", 300, ""),
    # how long left
    ("how much time is left", "left", None, ""),
    ("how much time is left on my timer", "left", None, ""),
    ("how much time is remaining on the pizza timer", "left", None, "pizza"),
    ("what's the status of my timer", "left", None, ""),
    ("status of the pizza timer", "left", None, "pizza"),
    ("combien de temps reste-t-il", "left", None, ""),
    ("combien de temps reste-t-il sur le minuteur", "left", None, ""),
    ("état du minuteur", "left", None, ""),
    ("quel est l'état du minuteur des pâtes", "left", None, "pates"),
    # cancel, stop
    ("cancel the timer", "cancel", None, ""),
    ("stop the timer", "cancel", None, ""),
    ("cancel my 5 minute timer", "cancel", None, "#300"),
    ("annule le minuteur", "cancel", None, ""),
    ("arrête le minuteur", "cancel", None, ""),
    ("remove the timer", "cancel", None, ""),
    # pause, resume
    ("pause the timer", "pause", None, ""),
    ("mets le minuteur en pause", "pause", None, ""),
    ("resume the timer", "resume", None, ""),
    ("unpause the timer", "resume", None, ""),
    ("reprends le minuteur", "resume", None, ""),
    # more time
    ("add 5 minutes", "add", 300, ""),
    ("add 5 minutes to the pizza timer", "add", 300, "pizza"),
    ("increase the timer by 5 minutes", "add", 300, ""),
    ("ajoute 5 minutes au minuteur", "add", 300, ""),
    # less time (Home Assistant's "decrease timer": new, 3 Dec)
    ("remove 5 minutes from the timer", "less", 300, ""),
    ("take 2 minutes off the pasta timer", "less", 120, "pasta"),
    ("subtract 2 minutes from the timer", "less", 120, ""),
    ("decrease the timer by 1 minute", "less", 60, ""),
    ("remove 30 seconds", "less", 30, ""),
    ("enlève 5 minutes au minuteur", "less", 300, ""),
    ("retire 2 minutes du minuteur des pâtes", "less", 120, "pates"),
])
def test_home_assistants_timer_wordings(text, action, seconds, label):
    c = tm.parse(text)
    assert c is not None and (c.action, c.seconds, c.label) == (action, seconds, label)
    if c.every is False and action == "cancel":
        assert not c.every


@pytest.mark.parametrize("text", ["take a break", "take off my shoes", "cut the lights by half",
                                  "lower the lights by 5 percent", "remove the bins at 5"])
def test_not_less_time(text):
    c = tm.parse(text)
    assert c is None or c.action != "less"


def test_less_time_said_and_done(tmp_path):
    t, clock = svc(tmp_path)
    t.handle("set a pasta timer for 10 minutes", context="c", household="h")
    out = t.handle("take 2 minutes off the pasta timer", context="c", household="h")
    assert out.handled and out.intent == "timer_less" and out.reply == "Took off 2 minutes: 8 minutes left on the pasta timer."
    (x,) = t.store.live("h")
    assert x.duration == 480 and x.remaining(clock.t) == 480
    t.handle("pause the timer", context="c", household="h")
    assert t.handle("enlève 5 minutes au minuteur", context="c", household="h").reply == \
        "J'ai enlevé 5 minutes : il reste 3 minutes."
    assert t.store.get(x.id).left == 180
    t.handle("resume the timer", context="c", household="h")
    t.handle("remove 10 minutes from the timer", context="c", household="h")       # more than is left: rings now
    clock.t += 1
    assert [e.kind for e in t.store.tick()] == ["ring"]
    assert t.handle("remove 2 minutes", context="c", household="nobody").handled is False     # no timer: not ours
    t.store.stop(x.id)
    t.handle("set a timer for 5 minutes", context="c", household="h")
    assert t.agent_op({"action": "less", "duration": "1 minute"}, "household", "h", "")["said"] == \
        "Took off 1 minute: 4 minutes left."                                          # the agent's tool too


# ── what the speakers show ───────────────────────────────────────────────────────────────────

def test_the_speakers_show_the_soonest_running_timer_of_their_household(tmp_path):
    t, clock = svc(tmp_path)
    assert st.wanted([], {}, "h", clock.t)["seconds"] == 0
    eggs = t.store.add(600, "eggs", household="h", said="eggs")
    t.store.add(300, "", household="elsewhere")                         # another household's
    t.store.add(30, "", household="h", kind="alarm", end=clock.t + 30)   # an alarm: never on the ring
    paused = t.store.add(60, "", household="h")
    t.store.pause(paused.id)                                             # paused: not shown (as in Home Assistant)
    clock.t += 100
    w = st.wanted(t.store.live(None), {}, "h", clock.t)
    assert (w["seconds"], w["left"], w["name"], w["ringing"]) == (600, 500, "eggs", False)
    at_speaker = t.store.add(120, "", household="elsewhere", where="pe1")   # set at a speaker: shown there
    w = st.wanted(t.store.live(None), {}, "h", clock.t)
    assert w["seconds"] == 120 and w["key"][0] == at_speaker.id
    t.store.extend(eggs.id, 600)
    t.store.cancel(at_speaker.id)
    w = st.wanted(t.store.live(None), {}, "h", clock.t)
    assert (w["seconds"], w["left"]) == (1200, 1100)
    assert st.wanted(t.store.live(None), {}, None, clock.t)["seconds"] == 300     # no household known: all of them


def test_ringing_only_where_logos_rings_on_the_speakers(tmp_path):
    t, clock = svc(tmp_path)
    x = t.store.add(60, "", household="h")
    clock.t += 60
    t.store.tick()
    assert st.wanted(t.store.live(None), {}, "h", clock.t)["ringing"] is False
    assert st.wanted(t.store.live(None), {x.id: "none"}, "h", clock.t)["ringing"] is False
    assert st.wanted(t.store.live(None), {x.id: "others"}, "h", clock.t)["ringing"] is True
    t.store.stop(x.id)
    assert st.wanted(t.store.live(None), {x.id: "target"}, "h", clock.t)["ringing"] is False


def test_speakers_and_ring_mode():
    assert st.speakers({"entity": KITCHEN, "speakers": {"pe2": HALL, "pe1": KITCHEN}}) == [HALL, KITCHEN]
    assert st.speakers({"entity": "", "speakers": {}}) == []
    assert st.ring_mode({}) == "both" and st.ring_mode({"TIMER_RING": " Tone "}) == "tone"
    assert st.ring_mode({"TIMER_RING": "loud"}) == "both"


def test_speaker_conf_reads_the_ring_mode(tmp_path, monkeypatch):
    from gateway import tts_host
    d = tts_host.config_dir({"XDG_CONFIG_HOME": str(tmp_path)})
    d.mkdir(parents=True, exist_ok=True)
    (d / tts_host.SETTINGS_FILE).write_text(f"ANNOUNCE_ENTITY={KITCHEN}\nTIMER_SPEAKERS=pe2:{HALL}\nTIMER_RING=words\n")
    conf = api.speaker_conf({"XDG_CONFIG_HOME": str(tmp_path), "HOME": str(tmp_path)})
    assert conf["ring"] == "words" and conf["speakers"] == {"pe2": HALL}


# ── pushing it ───────────────────────────────────────────────────────────────────────────────

class HA:
    """logos.speaker_timers in Home Assistant, as the integration answers it."""

    def __init__(self, answer=None):
        self.calls = []
        self.answer = answer or (lambda entities: {e: "ok" for e in entities})

    def __call__(self, env, entities, body):
        self.calls.append((list(entities), {k: body[k] for k in ("seconds", "left", "name", "ringing")}))
        out = self.answer(entities)
        if isinstance(out, Exception):
            raise out
        return out


def _pusher(tmp_path, monkeypatch, ha, mode="both", speakers=None):
    t, clock = svc(tmp_path)
    conf = {"entity": KITCHEN, "speakers": speakers if speakers is not None else {"pe2": HALL}, "sound": "", "ring": mode}
    monkeypatch.setattr(api, "speaker_conf", lambda env: dict(conf))
    app = {"timers": t, "speaker_timers_call": ha}
    p = st.Pusher(app, clock=clock)
    p._household = (clock.t, "h")
    app["speaker_timers"] = p
    t.listeners.append(p.poke)
    return app, t, clock, p


def test_pushed_on_change_once_and_again_when_forced(tmp_path, monkeypatch, caplog):
    caplog.set_level(logging.INFO)
    ha = HA()
    app, t, clock, p = _pusher(tmp_path, monkeypatch, ha)

    async def run():
        first = await p.push()                                  # at start: whatever a speaker still shows is cleared
        t.handle("set a secret pasta timer for 8 minutes", context="c", household="h")
        await p.push()
        clock.t += 30
        await p.push()                                          # the same timer: the speakers count down themselves
        await p.push(force=True)                                # a minute on, or a speaker came back
        t.handle("cancel the timer", context="c", household="h")
        await p.push()
        return first
    first = asyncio.run(run())
    assert first == {HALL: "ok", KITCHEN: "ok"}
    assert [c[1] for c in ha.calls] == [
        {"seconds": 0, "left": 0, "name": "", "ringing": False},
        {"seconds": 480, "left": 480, "name": "secret pasta", "ringing": False},
        {"seconds": 480, "left": 450, "name": "secret pasta", "ringing": False},
        {"seconds": 0, "left": 0, "name": "", "ringing": False}]
    assert ha.calls[0][0] == [HALL, KITCHEN]
    assert "2 of 2 speakers take Logos timers" in caplog.text and "secret" not in caplog.text


def test_no_integration_or_firmware_is_noted_and_not_asked_every_time(tmp_path, monkeypatch, caplog):
    caplog.set_level(logging.INFO)
    ha = HA(lambda entities: st.NoIntegration("answer 400"))
    app, t, clock, p = _pusher(tmp_path, monkeypatch, ha)

    async def run():
        a = await p.push()
        t.handle("set a timer for 8 minutes", context="c", household="h")
        b = await p.push()                                      # not asked again for a while
        clock.t += st.NO_INTEGRATION_S + 1
        ha.answer = lambda entities: {HALL: "ok", KITCHEN: "no_firmware"}
        c = await p.push()
        return a, b, c
    a, b, c = asyncio.run(run())
    assert a == b == {HALL: "no_integration", KITCHEN: "no_integration"} and len(ha.calls) == 2
    assert c == {HALL: "ok", KITCHEN: "no_firmware"}
    assert "0 of 2 speakers take Logos timers (no_integration)" in caplog.text
    assert "1 of 2 speakers take Logos timers (no_firmware)" in caplog.text


def test_home_assistant_unreachable_is_tried_again(tmp_path, monkeypatch):
    ha = HA(lambda entities: OSError("down"))
    app, t, clock, p = _pusher(tmp_path, monkeypatch, ha)

    async def run():
        a = await p.push()
        ha.answer = lambda entities: {e: "ok" for e in entities}
        b = await p.push()                                      # nothing changed, but the last one failed
        return a, b
    a, b = asyncio.run(run())
    assert a == {HALL: "unreachable", KITCHEN: "unreachable"} and b == {HALL: "ok", KITCHEN: "ok"}
    assert p.failed is False and len(ha.calls) == 2


def test_the_loop_pushes_a_change_a_moment_later_and_again_every_minute(tmp_path, monkeypatch):
    ha = HA()
    app, t, clock, p = _pusher(tmp_path, monkeypatch, ha)
    monkeypatch.setattr(st, "DEBOUNCE_S", 0.01)
    monkeypatch.setattr(st, "REPUSH_S", 0.2)

    async def run():
        task = asyncio.ensure_future(p.run())
        await asyncio.sleep(0.1)
        n0 = len(ha.calls)                                      # the start
        t.handle("set a timer for 8 minutes", context="c", household="h")
        t.handle("pause the timer", context="c", household="h")       # a burst: one or two calls, not more
        await asyncio.sleep(0.1)
        t.handle("resume the timer", context="c", household="h")
        await asyncio.sleep(0.5)                                # running: pushed again on its own
        task.cancel()
        return n0
    n0 = asyncio.run(run())
    assert n0 == 1 and ha.calls[0][1]["seconds"] == 0
    shown = [c for c in ha.calls if c[1]["seconds"] == 480]
    assert len(shown) >= 2                                      # the resume, then at least one minute's re-push


def test_sync_from_the_integration_needs_the_speakers_token(tmp_path, monkeypatch):
    ha = HA()
    a = web.Application()
    t, clock = svc(tmp_path)
    monkeypatch.setattr(api, "speaker_conf", lambda env: {"entity": KITCHEN, "speakers": {}, "sound": "", "ring": "both"})
    a["timers"] = t
    a["speaker_timers_call"] = ha
    st.register(a)

    async def run():
        async with TestClient(TestServer(a)) as c:
            a["speaker_timers"]._household = (clock.t, "h")
            await asyncio.sleep(0.5)                            # the push at start
            n = len(ha.calls)
            none = await c.post(st.SYNC_PATH, json={"event": "connected"})
            ok = await c.post(st.SYNC_PATH, json={"event": "connected"}, headers={"Authorization": f"Bearer {vc.token()}"})
            await asyncio.sleep(0.5)
            return n, none.status, ok.status, await ok.json(), len(ha.calls)
    n, none, ok, body, after = asyncio.run(run())
    assert n == 1 and none == 401 and ok == 200 and body == {"ok": True} and after == 2


# ── ringing on the speakers themselves ───────────────────────────────────────────────────────

def _ringing(tmp_path, monkeypatch, ha, mode="both", label="pasta", speakers=None):
    from gateway import push, speaker_voice
    app, t, clock, p = _pusher(tmp_path, monkeypatch, ha, mode, speakers)
    said = []
    app["timers_announce"] = lambda entity, words, sound, env: said.append((entity, tts.unmark(words)[0]))
    monkeypatch.setattr(speaker_voice, "said", lambda app, agent, words, env=None: words)

    async def send_to(app, username, group, message):
        return 1
    monkeypatch.setattr(push, "send_to", send_to)
    t.handle(f"set a {label} timer for 1 minute".replace("a  ", "a "), context="speaker:pe2", household="h", where="pe2")
    clock.t += 60
    return app, t, clock, p, said


def _ring(app, t, clock, times=1):
    for i in range(times):
        if i:
            clock.t += tm.RING_EVERY_S
        for ev in t.store.tick():
            if ev.kind == "ring":
                asyncio.run(api.ring(app, ev.timer, ev.first))


def test_both_says_which_timer_once_then_every_speaker_rings_until_stopped_on_one(tmp_path, monkeypatch):
    ha = HA()
    app, t, clock, p, said = _ringing(tmp_path, monkeypatch, ha)
    _ring(app, t, clock, times=3)
    assert said == [(HALL, "Your pasta timer is done.")]                       # once, where it was set
    (x,) = t.store.ringing("h")
    assert t.ring_device == {x.id: "target"}
    assert ha.calls[-1] == ([HALL, KITCHEN], {"seconds": 0, "left": 0, "name": "", "ringing": True})
    # Stopped on one speaker (its press: the integration's ring_ended / press): every speaker stops.
    t.stop_ringing("button")
    asyncio.run(p.push())
    assert ha.calls[-1][1]["ringing"] is False


def test_tone_rings_at_once_without_words(tmp_path, monkeypatch):
    ha = HA()
    app, t, clock, p, said = _ringing(tmp_path, monkeypatch, ha, mode="tone")
    _ring(app, t, clock, times=2)
    assert said == [] and ha.calls[-1][1]["ringing"] is True


def test_words_rings_as_before(tmp_path, monkeypatch):
    ha = HA()
    app, t, clock, p, said = _ringing(tmp_path, monkeypatch, ha, mode="words")
    _ring(app, t, clock, times=2)
    assert said == [(HALL, "Your pasta timer is done.")] * 2 and not any(c[1]["ringing"] for c in ha.calls)


def test_a_speaker_without_the_firmware_is_still_told_every_20_seconds(tmp_path, monkeypatch):
    ha = HA(lambda entities: {HALL: "no_firmware", KITCHEN: "ok"})
    app, t, clock, p, said = _ringing(tmp_path, monkeypatch, ha, mode="tone")
    _ring(app, t, clock, times=2)
    (x,) = t.store.ringing("h")
    assert t.ring_device == {x.id: "others"}                    # the kitchen rings by itself
    assert said == [(HALL, "Your pasta timer is done.")] * 2    # the hall, where it was set, is told as before


def test_no_integration_rings_as_before(tmp_path, monkeypatch):
    ha = HA(lambda entities: st.NoIntegration("answer 400"))
    app, t, clock, p, said = _ringing(tmp_path, monkeypatch, ha, mode="both")
    _ring(app, t, clock, times=3)
    assert said == [(HALL, "Your pasta timer is done.")] * 3
    assert list(t.ring_device.values()) == ["none"]


def test_stopped_while_the_words_were_said_does_not_ring(tmp_path, monkeypatch):
    ha = HA()
    app, t, clock, p, said = _ringing(tmp_path, monkeypatch, ha)

    def announce(entity, words, sound, env):
        said.append(entity)
        t.stop_ringing("speaker stop word")                    # "Stop" during the announcement
    app["timers_announce"] = announce
    _ring(app, t, clock)
    assert said == [HALL] and not any(c[1]["ringing"] for c in ha.calls)


def test_a_ring_ended_on_the_speaker_stops_the_timer(tmp_path, caplog):
    from tests.unit.test_speaker_button import _app, _press
    caplog.set_level(logging.INFO)
    t, clock = svc(tmp_path)
    t.handle("set a timer for 1 minute", context="x", household="household")
    clock.t += 60
    t.store.tick()
    ((status, out),) = _press(tmp_path, _app(tmp_path, timers=t), ("button", "ring_ended"))
    assert status == 200 and out == {"action": "none"} and t.store.ringing(None) == []
    assert list(t.ended_by.values()) == ["speaker"]
    assert "speaker: ring ended; 1 ringing timer stopped" in caplog.text


def test_sync_path_passes_the_login_check():
    """Home Assistant's timer sync carries the speaker's token, not a login: the login check lets it through
    to speaker_timers, which checks the token itself (the 401 of 4 Dec)."""
    from gateway.auth import middleware
    from gateway import speaker_timers
    assert speaker_timers.SYNC_PATH in middleware._PUBLIC_PATHS
