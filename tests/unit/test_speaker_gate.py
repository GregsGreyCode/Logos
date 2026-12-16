"""Speech that is not for the agent says nothing, and nothing is kept (gateway/speaker_gate.py, speaker_tv.py)."""
import asyncio
import json
from pathlib import Path

import pytest

from gateway import request_record as rr, speaker_gate as sg, speaker_tests as st, speaker_tv, voice_converse as vc
from tests.unit.test_speaker_tests import _speak, env, flip      # noqa: F401  (fixture)
from tests.unit.test_voice_converse import FakeClient, FakeLinks, ev


def words(n):
    return " ".join(["word"] * n)


@pytest.fixture(autouse=True)
def _fresh():
    speaker_tv.forget()
    yield
    speaker_tv.forget()


def conf(tmp_path, text):
    d = tmp_path / "logos"
    d.mkdir(parents=True, exist_ok=True)
    (d / "speaker").write_text(text)
    (d / "home-assistant").write_text("HA_URL=http://192.0.2.9:8123\nHA_TOKEN=x\n")
    (d / "home-assistant").chmod(0o600)


class FakeHA:
    """Records every request Logos makes to Home Assistant."""
    def __init__(self, monkeypatch, states):
        self.calls, self.states = [], states
        monkeypatch.setattr(speaker_tv.urllib.request, "urlopen", self.urlopen)

    def urlopen(self, req, timeout=None):
        self.calls.append((req.get_method(), req.full_url))
        path = req.full_url.split("8123", 1)[1]
        rows = self.states
        body = rows if path == "/api/states" else next(r for r in rows if path.endswith(r["entity_id"]))

        class R:
            def __enter__(s): return s
            def __exit__(s, *a): return False
            def read(s): return json.dumps(body).encode()
        return R()


def tv(state="on", eid="media_player.living_room_tv", dc="tv"):
    return {"entity_id": eid, "state": state, "attributes": {"device_class": dc}}


# ── the token ─────────────────────────────────────────────────────────────────────────────────

def test_the_token_alone_is_silence_whatever_the_case_spaces_or_full_stop():
    for said in ("[not for me]", "[Not For Me]", "  [not for me].  ", "[not  for me]."):
        assert sg.is_token(said), said
    for said in ("Sorry [not for me]", "[not for me] but the lights are off", "", None, "Not for me"):
        assert not sg.is_token(said), said


# ── the bounds ────────────────────────────────────────────────────────────────────────────────

def test_the_bounds_with_the_tv_on_off_and_unknown(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    conf(tmp_path, "TTS_BIND=192.0.2.2\nANNOUNCE_ENTITY=assist_satellite.kitchen\n")
    ha = FakeHA(monkeypatch, [tv("on")])
    run = lambda n, known=False: asyncio.run(sg.too_long(n, known, "pe1"))      # noqa: E731
    assert not run(sg.WORDS_TV) and run(sg.WORDS_TV + 1)                         # the TV is on
    assert run(sg.WORDS_QUIET + 1)                                               # too long either way
    speaker_tv.forget()
    FakeHA(monkeypatch, [tv("off")])
    assert not run(sg.WORDS_TV + 1) and not run(sg.WORDS_QUIET) and run(sg.WORDS_QUIET + 1)   # off
    speaker_tv.forget()

    def broken(*a, **k):
        raise OSError("down")
    monkeypatch.setattr(speaker_tv.urllib.request, "urlopen", broken)
    assert not run(sg.WORDS_TV + 1) and not run(sg.WORDS_QUIET) and run(sg.WORDS_QUIET + 1)   # unknown counts as off
    assert ha.calls


def test_a_recognised_voice_has_higher_bounds(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    conf(tmp_path, "TTS_BIND=192.0.2.2\nANNOUNCE_ENTITY=assist_satellite.kitchen\n")
    FakeHA(monkeypatch, [tv("on")])
    on, off = sg.limits(True)
    assert on > sg.WORDS_TV and off > sg.WORDS_QUIET
    assert not asyncio.run(sg.too_long(on, True, "pe1")) and asyncio.run(sg.too_long(on + 1, True, "pe1"))
    assert asyncio.run(sg.too_long(sg.WORDS_TV + 1, False, "pe1"))


def test_the_tv_is_read_only_when_the_length_is_between_the_bounds(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    conf(tmp_path, "TTS_BIND=192.0.2.2\nANNOUNCE_ENTITY=assist_satellite.kitchen\n")
    ha = FakeHA(monkeypatch, [tv("on")])
    asyncio.run(sg.too_long(5, False, "pe1"))
    asyncio.run(sg.too_long(sg.WORDS_QUIET + 5, False, "pe1"))
    assert ha.calls == []


# ── which TV, read only ───────────────────────────────────────────────────────────────────────

def test_the_config_key_names_the_tv_and_wins(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    conf(tmp_path, "TTS_BIND=192.0.2.2\nSPEAKER_TVS=pe1:media_player.den_tv\nANNOUNCE_ENTITY=assist_satellite.kitchen\n")
    ha = FakeHA(monkeypatch, [tv("on", "media_player.den_tv", dc=""), tv("on")])
    assert speaker_tv.entity_for("pe1") == "media_player.den_tv" and speaker_tv.is_on("pe1")
    assert speaker_tv.entity_for("other") == ""                       # named for this house: none for another speaker
    assert [c[1].split("8123")[1] for c in ha.calls] == ["/api/states/media_player.den_tv"]


def test_the_one_tv_of_the_one_speaker_is_picked_and_the_lookup_is_kept(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    conf(tmp_path, "TTS_BIND=192.0.2.2\nANNOUNCE_ENTITY=assist_satellite.kitchen\n")
    ha = FakeHA(monkeypatch, [tv("on"), tv("on", "media_player.kitchen_media_player", dc="speaker")])
    assert speaker_tv.is_on("pe1") and speaker_tv.is_on("pe1")
    assert len(ha.calls) == 2                                          # the lookup once, the state once, then cached


def test_two_tvs_or_two_speakers_or_none_is_no_tv(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    conf(tmp_path, "TTS_BIND=192.0.2.2\nANNOUNCE_ENTITY=assist_satellite.kitchen\n")
    FakeHA(monkeypatch, [tv("on"), tv("on", "media_player.bedroom_tv")])
    assert speaker_tv.entity_for("pe1") == "" and not speaker_tv.is_on("pe1")
    speaker_tv.forget()
    FakeHA(monkeypatch, [tv("on", dc="speaker")])
    assert speaker_tv.entity_for("pe1") == ""
    speaker_tv.forget()
    conf(tmp_path, "TTS_BIND=192.0.2.2\nANNOUNCE_ENTITY=assist_satellite.kitchen\n"
                   "TIMER_SPEAKERS=pe1:assist_satellite.kitchen,pe2:assist_satellite.den\n")
    FakeHA(monkeypatch, [tv("on")])
    assert speaker_tv.entity_for("pe1") == ""


def test_off_standby_and_unavailable_are_off(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    conf(tmp_path, "TTS_BIND=192.0.2.2\nANNOUNCE_ENTITY=assist_satellite.kitchen\n")
    for state, expect in (("off", False), ("standby", False), ("unavailable", False), ("playing", True), ("on", True)):
        speaker_tv.forget()
        FakeHA(monkeypatch, [tv(state)])
        assert speaker_tv.is_on("pe1") is expect, state


def test_no_service_is_ever_called_on_the_tv(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    conf(tmp_path, "TTS_BIND=192.0.2.2\nANNOUNCE_ENTITY=assist_satellite.kitchen\n")
    ha = FakeHA(monkeypatch, [tv("on")])
    asyncio.run(sg.too_long(sg.WORDS_TV + 1, False, "pe1"))
    speaker_tv.is_on("pe1")
    assert ha.calls and all(m == "GET" and "/api/services" not in u for m, u in ha.calls)
    src = Path(speaker_tv.__file__).read_text()
    assert "POST" not in src and "/api/services" not in src.replace("/api/services\"", "")


# ── at the speaker ────────────────────────────────────────────────────────────────────────────

def _heard(tmp_path, monkeypatch, text, reply=None, tv_state="on"):
    """One request that Logos does not handle itself; (the reply, the records, the agent's client)."""
    conf(tmp_path / ".config", "TTS_BIND=192.0.2.2\nANNOUNCE_ENTITY=assist_satellite.kitchen\n")
    FakeHA(monkeypatch, [tv(tv_state)])
    speaker_tv.forget()
    client = FakeClient([ev("token", reply), ev("run_completed", reply)] if reply else [])
    links = FakeLinks(client)
    out, rows = _speak(tmp_path / ".config", monkeypatch, None, text, links=links)
    return out, rows, client


def test_long_speech_with_the_tv_on_is_silence_and_nothing_is_kept(env, tmp_path, monkeypatch):
    posted = []
    monkeypatch.setattr(vc, "post_not_done", lambda *a, **k: posted.append(a))
    kept = []
    monkeypatch.setattr(vc, "_not_understood", lambda *a, **k: kept.append(a))
    monkeypatch.setattr(vc.fast_home, "homeish", lambda t: True)          # it would have gone to "not understood"
    out, rows, client = _heard(tmp_path, monkeypatch, "Alexa, turn on " + words(sg.WORDS_TV + 3), "Done.")
    assert out["speech"] == "" and out["continue"] is False and "ring" not in out
    assert client.started == [] and posted == [] and kept == []
    assert rows[-1]["outcome"] == "not_for_me" and rows[-1]["reason"] == "too_long" and rows[-1]["handled_by"] == "nobody"
    assert "ignore_overheard" in rows[-1]["tests"]
    fast_rows = list((tmp_path / ".config").rglob("*not-understood*"))
    assert fast_rows == []


def test_the_same_length_with_the_tv_off_goes_to_the_agent(env, tmp_path, monkeypatch):
    out, rows, client = _heard(tmp_path, monkeypatch, "Alexa, remind me of " + words(sg.WORDS_TV + 3), "Okay.", "off")
    assert client.started and out["speech"] != "" and rows[-1].get("reason") != "too_long"


def test_a_fixed_command_of_any_length_is_never_gated(env, tmp_path, monkeypatch):
    out, rows = _speak(tmp_path, monkeypatch, None, "Alexa, um.")      # a fixed outcome before the gate
    assert rows[-1]["reason"] == "filler"
    from gateway import timers_api
    # the gate sits after every fixed handler: a request they took never reaches it
    src = Path(vc.__file__).read_text()
    gate = src.index("speaker_gate.too_long(")
    for name in ("timers_api.at_speaker(", "routines_api.at_speaker(", "fast_home_api.at_speaker(", "speaker_music.at_speaker(",
                 "_basics(request.app"):
        assert src.index(name) < gate, name


def test_the_switch_turns_the_gate_off(env, tmp_path, monkeypatch):
    flip("ignore_overheard", False, env)
    out, rows, client = _heard(tmp_path, monkeypatch, "Alexa, turn on " + words(sg.WORDS_QUIET + 20), "Okay.")
    assert client.started and out["speech"] != ""
    assert st.BY_ID["ignore_overheard"].default is True and st.on("ignore_overheard", env) is False


def test_the_agents_token_is_silence_in_a_plain_answer_and_is_not_kept(env, tmp_path, monkeypatch):
    learned = []
    monkeypatch.setattr(vc.voice_learn, "note_turn", lambda *a, **k: learned.append(k))
    out, rows, client = _heard(tmp_path, monkeypatch, "Alexa, so then he said we should go", "[Not for me].", "off")
    assert client.started and out["speech"] == "" and out["continue"] is False
    assert rows[-1]["outcome"] == "not_for_me" and rows[-1]["reason"] == "agent_said_not_for_me"
    assert rows[-1]["handled_by"] == "agent" and learned == []
    assert sg.TOKEN in client.started[0][1]["instructions"]


def test_a_sentence_that_only_mentions_the_token_is_spoken(env, tmp_path, monkeypatch):
    out, rows, client = _heard(tmp_path, monkeypatch, "Alexa, what is the token", "It is [not for me] sometimes.", "off")
    assert out["speech"] != ""


def test_a_streamed_answer_that_starts_with_the_token_is_never_spoken_and_no_filler_follows():
    sent = []

    async def send(w, filler):
        sent.append((w, filler))

    async def deltas():
        yield "delta", "["
        await asyncio.sleep(0.15)                    # slower than the filler's delay
        yield "delta", "not for me]"
        yield "done", "[not for me]"
    got = asyncio.run(vc.speak_as_it_comes(deltas(), send, filler="One moment.", filler_after=0.05))
    assert got[0] == "ok" and got[1] == "[not for me]" and sent == []


def test_a_filler_said_before_the_first_words_cannot_be_taken_back():
    sent = []

    async def send(w, filler):
        sent.append((w, filler))

    async def deltas():
        await asyncio.sleep(0.15)
        yield "delta", "[not for me]"
        yield "done", "[not for me]"
    asyncio.run(vc.speak_as_it_comes(deltas(), send, filler="One moment.", filler_after=0.05))
    assert sent == [("One moment.", True)]            # silence after it: the one case that cannot be avoided


def test_the_speaker_chat_plugin_posts_nothing_for_the_token():
    src = Path(vc.__file__).parents[1].joinpath("infra/agent-plugins/logos-speaker-chat/__init__.py").read_text()
    assert f'== "{sg.TOKEN}"' in src and sg.TOKEN == vc.NOT_FOR_ME


# ── the record ────────────────────────────────────────────────────────────────────────────────

def test_the_new_reasons_are_fixed_words_with_texts_and_a_digest_line():
    from gateway import failure_digest as fd
    for why in (rr.TOO_LONG, rr.AGENT_SAID_NOT_FOR_ME):
        assert why in rr.REASONS and rr.REASON_WORDS[why]
        rec = {"where": "speaker", "agent": "household", "at": 1.0, "id": "r1", "reason": why, "outcome": "not_for_me"}
        keys = [k for k, *_ in fd.from_records([rec])]
        assert keys and all(k in fd.LINES for k in keys)
    assert [k for k, *_ in fd.from_records([{"where": "speaker", "agent": "household", "at": 1.0, "id": "r1",
                                             "reason": "too_long", "outcome": "not_for_me"}])] == ["speaker.too_long"]
