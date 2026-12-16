"""Ending the listening when a TV keeps the speaker open (speaker test ``tv_end``, 16 Dec): the container's part
(gateway/stt_tail.py, gateway/stt.py), the dashboard's part (gateway/voice_tv_end.py) and the request's record.

Sound is made up (noise that swells like syllables), as in test_stt.py: it proves the rules, not the real speaker."""
import asyncio

import numpy as np
import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import speaker_tests, speaker_tv, stt, stt_tail, voice_complete as vcomp, voice_converse as vc, wake_host
from gateway import voice_tv_end
from gateway import voiceprint as vp
from tests.unit.test_stt import ScriptEars, pcm_of, room, sound, take, wyoming    # noqa: F401 (the fixture)
from tests.unit.test_fast_home import HOUSEHOLD
from tests.unit.test_voice_complete import app_for, home, speaker_file, ON       # noqa: F401 (the fixture)


def watch():
    return stt_tail.TailWatch(stt.Pauses(stt.END_PAUSE_S), stt.TRIM_FRAME_S, stt.TRIM_KEEP_AFTER_S, stt.TRIM_QUIETER_DB)


def feed(w, audio, chunk_s=0.03):
    """[(seconds into the audio when reported, samples, seconds quiet)]"""
    pcm, step, out = pcm_of(audio), int(chunk_s * vp.RATE) * 2, []
    for i in range(0, len(pcm), step):
        for samples, quiet in w.add(pcm[i:i + step]):
            out.append((round(min(i + step, len(pcm)) / 2 / vp.RATE, 1), samples, round(quiet, 1)))
    return out


REQUEST = lambda: take(sound(2.0, -12), room(0.8), sound(9.0, -32, seed=1))        # noqa: E731  a TV 20 dB down


# ── the container's measure ──────────────────────────────────────────────────────────────────

def test_a_request_then_a_quiet_tv_is_reported_two_seconds_after_it_with_the_samples_of_its_pause():
    got = feed(watch(), REQUEST())
    at, samples, quiet = got[0]                        # (the TV's own gaps make later pauses, and later reports)
    assert samples == int(2.3 * vp.RATE) and quiet == 2.0 and 4.0 <= at <= 4.2     # not 15 s: 2 s after the last word
    turn_found = []
    turn, pcm = stt.Turn(), pcm_of(REQUEST())
    for i in range(0, len(pcm), 960):
        upto = turn.add(pcm[i:i + 960])
        if upto:
            turn_found.append(upto)
    assert turn_found[0] == samples                    # the same pause as the one the words so far are made for


def test_the_person_going_on_or_the_tv_getting_louder_is_never_reported():
    assert feed(watch(), take(sound(2.0, -12), room(0.8), sound(1.0, -14, seed=1), room(0.8), sound(5.0, -12, seed=2))) == []
    assert feed(watch(), take(sound(2.0, -12), room(0.8), sound(0.8, -32, seed=1), sound(5.0, -22, seed=3))) == []   # TV up
    assert feed(watch(), take(sound(2.0, -12), room(0.8), sound(1.0, -32, seed=1), sound(0.3, -12, seed=2),
                              sound(0.7, -32, seed=4))) == []                    # one loud word 1 s in, then quiet again
    assert feed(watch(), take(sound(8.0, -12))) == []                           # no pause at all (a TV as loud)
    assert feed(watch(), take(sound(0.2, -12), room(1.0), sound(5.0, -32, seed=1))) == []     # a click is no request


def test_a_pause_shorter_than_two_seconds_is_not_enough():
    assert feed(watch(), take(sound(2.0, -12), room(0.8), sound(0.9, -32, seed=1))) == []     # 1.7 s since the request
    assert len(feed(watch(), take(sound(2.0, -12), room(0.8), sound(1.3, -32, seed=1)))) == 1


def test_a_louder_moment_late_in_the_wait_drops_that_pause_and_the_next_one_is_looked_for():
    audio = take(sound(2.0, -12), room(0.8), sound(1.0, -32, seed=1), sound(0.4, -14, seed=2), room(0.8),
                 sound(4.0, -32, seed=3))
    got = feed(watch(), audio)
    assert len(got) == 1 and got[0][1] > int(4.2 * vp.RATE)                      # the second pause, not the first


def test_in_a_quiet_room_it_also_reports_which_the_route_ignores_without_a_tv():
    assert len(feed(watch(), take(sound(2.0, -12), room(4.0)))) == 1


def test_it_is_off_unless_the_switch_is_on_and_the_client_asked(wyoming):
    on = stt.Ears("", "", "")
    on.set_tests({"tv_end": True})
    assert on.tailing() is True and stt.Ears("", "", "").tailing() is False


# ── through the handler ──────────────────────────────────────────────────────────────────────

def speak(wy, ears, audio, client, tail=True):
    """One turn through the real handler. ``client(text, quiet)`` plays the integration: asked at each logos-tail."""
    async def run():
        h = stt.make_handler(ears, stt.Heard())()
        await h.handle_event(wy.Transcribe(language="en").event())
        await h.handle_event(wy.Event(stt.STREAM_EVENT, {"version": 1, **({"tail": True} if tail else {})}))
        await h.handle_event(wy.AudioStart(rate=vp.RATE, width=2, channels=1).event())
        pcm, step, sent, seen, said = pcm_of(audio), 960, 0, 0, {}
        for i in range(0, len(pcm), step):
            await h.handle_event(wy.AudioChunk(rate=vp.RATE, width=2, channels=1, audio=pcm[i:i + step]).event())
            sent = min(i + step, len(pcm))
            if h.asking is not None and not h.asking.done():
                await asyncio.wait([h.asking])
            new, seen = h.written[seen:], len(h.written)
            done = None
            for t, d in new:
                if t == stt.HEARD_EVENT:
                    said[d["samples"]] = d["text"]
                if t == stt.TAIL_EVENT and client(said[d["samples"]], d["quiet"]):
                    done = d["samples"]
            if done:
                await h.handle_event(wy.Event(stt.END_EVENT, {"why": "tv_quiet", "samples": done}))
                break
        assert await h.handle_event(wy.AudioStop().event()) is False
        return h, round(sent / 2 / vp.RATE, 1)
    return asyncio.run(run())


def test_a_quiet_tail_is_sent_and_ends_the_turn_with_the_words_before_it_only(wyoming):
    ears = ScriptEars({2.3: "What does this word mean"})
    ears.set_tests({"tv_end": True})
    h, sent = speak(wyoming, ears, REQUEST(), lambda text, quiet: True)
    kinds = [t for t, _ in h.written]
    assert kinds == [stt.HEARD_EVENT, stt.TAIL_EVENT, "transcript"]
    assert h.written[1][1] == {"samples": int(2.3 * vp.RATE), "quiet": 2.0}
    assert h.written[2][1]["text"] == "What does this word mean"
    assert 4.0 <= sent <= 4.2                                                     # 11.8 s were coming


def test_the_record_says_the_tv_rule_ended_it_and_after_how_long(wyoming):
    ears, heard = ScriptEars({2.3: "Hello there"}), stt.Heard()
    ears.set_tests({"tv_end": True})

    async def run():
        h = stt.make_handler(ears, heard)()
        await h.handle_event(wyoming.Event(stt.STREAM_EVENT, {"tail": True}))
        await h.handle_event(wyoming.AudioStart(rate=vp.RATE, width=2, channels=1).event())
        pcm = pcm_of(take(sound(2.0, -12), room(0.8), sound(2.0, -32, seed=1)))
        for i in range(0, len(pcm), 960):
            await h.handle_event(wyoming.AudioChunk(rate=vp.RATE, width=2, channels=1, audio=pcm[i:i + 960]).event())
            if h.asking is not None and not h.asking.done():
                await asyncio.wait([h.asking])
        await h.handle_event(wyoming.Event(stt.END_EVENT, {"why": "tv_quiet", "samples": int(2.3 * vp.RATE)}))
        await h.handle_event(wyoming.AudioStop().event())
    asyncio.run(run())
    row = heard.find()[0]
    assert row["stopped"] == "tv_quiet" and row["listened"] == 4.8 and row["trimmed"] == round(4.8 - 2.3, 1)


def test_nothing_is_sent_when_the_switch_is_off_or_the_client_did_not_ask(wyoming):
    for tests, tail in (({}, True), ({"tv_end": True}, False)):
        ears = ScriptEars({})
        ears.set_tests(tests)
        h, sent = speak(wyoming, ears, REQUEST(), lambda t, q: True, tail=tail)
        assert not [t for t, _ in h.written if t in (stt.TAIL_EVENT, stt.HEARD_EVENT)] and sent == 11.8


def test_the_end_is_only_taken_for_a_pause_that_was_reported(wyoming):
    """A client that says tv_quiet for samples nobody sent is not believed: everything is heard, as ever."""
    ears = ScriptEars({})
    ears.set_tests({"tv_end": True})

    async def run():
        h = stt.make_handler(ears, stt.Heard())()
        await h.handle_event(wyoming.Event(stt.STREAM_EVENT, {"tail": True}))
        await h.handle_event(wyoming.AudioStart(rate=vp.RATE, width=2, channels=1).event())
        await h.handle_event(wyoming.AudioChunk(rate=vp.RATE, width=2, channels=1, audio=pcm_of(sound(2.0, -12))).event())
        await h.handle_event(wyoming.Event(stt.END_EVENT, {"why": "tv_quiet", "samples": 16000}))
        await h.handle_event(wyoming.AudioStop().event())
        return h
    h = asyncio.run(run())
    assert h.written[-1][1]["text"] == "2.0"


# ── the dashboard's yes or no ────────────────────────────────────────────────────────────────

@pytest.fixture
def tv(home, monkeypatch):
    """A house with one speaker and a TV that is on; the switch on."""
    speaker_file(home, ON + "SPEAKER_TVS=dev1:media_player.living_room_tv\nTIMER_SPEAKERS=dev1:assist_satellite.living_room\n")
    state = {"on": True, "asked": []}

    async def is_on(device, env=None, budget=1.0):
        state["asked"].append(device)
        return state["on"]
    monkeypatch.setattr(speaker_tv, "is_on_async", is_on)
    monkeypatch.setenv("LOGOS_SPEAKER_TESTS", str(home / "tests.json"))
    speaker_tests.save("tv_end", True)
    state["off"] = lambda: speaker_tests.save("tv_end", False)
    return state


def named(home):
    return app_for(home, definition={**HOUSEHOLD, "speaker_name": "Gary"})


def ask(app, text, tail=2.0, device="dev1", **extra):
    async def run():
        async with TestClient(TestServer(app())) as c:
            body = {"text": text, **({"tail": tail} if tail is not None else {}), **({"device": device} if device else {}), **extra}
            r = await c.post(vcomp.PATH, json=body, headers={"Authorization": f"Bearer {vc.token()}"})
            return r.status, await r.json()
    return asyncio.run(run())


def test_with_the_switch_and_the_tv_on_a_finished_request_ends(home, tv):
    app = named(home)
    for text in ("What does this word mean in French?", "Gary, what is the capital of France", "Tell me a joke.", "Yes."):
        assert ask(app, text) == (200, {"complete": True}), text
    assert set(tv["asked"]) == {"dev1"}


def test_every_guard_says_no(home, tv):
    app = named(home)
    assert ask(app, "Tell me a joke.", tail=1.0) == (200, {"complete": False})        # the container's figure too short
    assert ask(app, "Tell me a joke.", tail="soon") == (200, {"complete": False})
    for text in ("Tell me about the", "What does this mean and", "Add milk,", "Gary.", "Hey Gary", "Hey Gary!", "...", "[nothing heard]",
                 "word " * 40, "x" * 700):
        assert ask(app, text) == (200, {"complete": False}), text
    tv["on"] = False
    assert ask(app, "Tell me a joke.") == (200, {"complete": False})                  # the TV is off or not known
    tv["on"] = True
    tv["off"]()
    assert ask(app, "Tell me a joke.") == (200, {"complete": False})                  # the switch is off (the default)
    assert not speaker_tests.BY_ID["tv_end"].default


def test_without_the_device_the_only_speaker_is_used_and_the_tv_is_only_read(home, tv):
    app = app_for(home)
    assert ask(app, "Tell me a joke.", device="") == (200, {"complete": True}) and tv["asked"][-1] == "dev1"
    src = open(voice_tv_end.__file__).read()
    assert "media_player." not in src.replace("media_player.living_room_tv", "")  # no entity id, no service call anywhere
    assert "call_service" not in src and "POST" not in src.split('"""', 2)[2].split("def ")[0].replace("POST /api", "")


def test_an_answer_without_a_tail_is_the_old_route_unchanged(home, tv):
    speaker_file(home, ON)
    app = app_for(home)
    assert ask(app, "Tell me a joke.", tail=None) == (200, {"complete": False})        # for the agent: never whole
