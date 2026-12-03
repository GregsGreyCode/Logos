"""The house speaker, sooner (Greg, 3 Dec): thinking per turn, a filler, the first sentence early, end-to-end times."""
import asyncio
import json

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import model_guard as mg
from gateway import tts, tts_host
from gateway import voice_converse as vc
from gateway import voice_timing as vt
from tests.unit.test_voice_converse import FakeClient, FakeLinks, ev


@pytest.fixture(autouse=True)
def _fresh(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.delenv("LOGOS_VOICE_AGENT", raising=False)
    monkeypatch.delenv(vc.STREAM_ENV, raising=False)
    vc._chains.clear()
    yield
    vc._chains.clear()


# ── thinking: off at the speaker unless asked or set to Always; chats untouched ──────────────────────────────────

def test_the_default_is_no_thinking_unless_asked():
    assert vc.SPEAKER_THINK_DEFAULT == vc.THINK_ASKED
    assert vc.think_mode({}) == "asked" and vc.think_mode({"speaker_think": "nonsense"}) == "asked"
    assert not vc.thinks({}, "what's the weather tomorrow?")
    for asked in ("Think about it: should I take the train?", "take your time, what should we cook?",
                  "think it through, which is cheaper", "Réfléchis bien : on part quand ?", "prends ton temps, c'est quoi"):
        assert vc.thinks({}, asked), asked
    assert vc.thinks({"speaker_think": "always"}, "what time is it?")


def test_the_guard_lets_a_thinking_turn_think_and_stops_the_rest():
    assert mg.THINK_MARK in vc.THINK_RULE and mg.THINK_MARK not in vc.INSTRUCTIONS + vc.SHORT_RULE
    sys_quick = {"role": "system", "content": "Soul. " + vc.INSTRUCTIONS + " " + vc.SHORT_RULE}
    sys_think = {"role": "system", "content": "Soul. " + vc.INSTRUCTIONS + " " + vc.THINK_RULE}
    for sys_msg, effort in ((sys_quick, "none"), (sys_think, "medium")):
        body = json.dumps({"reasoning_effort": "medium", "messages": [sys_msg, {"role": "user", "content": "hi"}]}).encode()
        assert json.loads(mg.quick_for_speaker("/v1/chat/completions", body))["reasoning_effort"] == effort
    # A chat turn (no speaker instructions) is never touched, whatever it says.
    chat = json.dumps({"reasoning_effort": "medium", "messages": [{"role": "system", "content": "Soul."},
                                                                  {"role": "user", "content": vc.THINK_RULE}]}).encode()
    assert mg.quick_for_speaker("/v1/chat/completions", chat) == chat


def _app(links, definition=None, timings=None):
    def make():
        a = web.Application()
        a["agent_links"] = links
        vc.register(a)
        a["voice_timings"] = timings if timings is not None else vt.Timings(None)
        return a
    if definition is not None:
        links.runtime.load = lambda name: {"name": name, "model": {}, **definition}
    return make


def _post(make, body, raw=False):
    async def run():
        async with TestClient(TestServer(make())) as client:
            r = await client.post(vc.PATH, json=body, headers={"Authorization": f"Bearer {vc.token()}"})
            return r.status, r.headers.get("Content-Type", ""), (await r.text())
    status, ctype, text = asyncio.run(run())
    return status, ctype, (text if raw else json.loads(text))


def test_a_speaker_turn_asks_for_a_short_answer_or_for_thinking():
    links = FakeLinks(FakeClient([ev("run_completed", "Sunny.")]))
    t = vt.Timings(None)
    _post(_app(links, timings=t), {"text": "weather tomorrow?", "device_id": "pe1"})
    kw = links._client.started[-1][1]
    assert vc.SHORT_RULE in kw["instructions"] and vc.THINK_RULE not in kw["instructions"]
    assert t.rows[-1]["path"] == "model" and t.rows[-1]["thinking"] is False

    _post(_app(links, timings=t), {"text": "think about it, train or car to the coast?", "device_id": "pe1"})
    kw = links._client.started[-1][1]
    assert vc.THINK_RULE in kw["instructions"] and vc.SHORT_RULE not in kw["instructions"]
    assert t.rows[-1]["thinking"] is True

    _post(_app(links, {"speaker_think": "always"}, timings=t), {"text": "weather?", "device_id": "pe2"})
    assert vc.THINK_RULE in links._client.started[-1][1]["instructions"] and t.rows[-1]["thinking"] is True


# ── speaking sooner ─────────────────────────────────────────────────────────────────────────────────────────────

def test_sentences_split_in_english_and_french():
    assert vc.split_sentences("It's sunny. Take a hat! And the rest") == (["It's sunny.", "Take a hat!"], "And the rest")
    assert vc.split_sentences("Dr. Smith is in at 10.30 a.m. on Monday. Ok") == (
        ["Dr. Smith is in at 10.30 a.m. on Monday."], "Ok")
    done, rest = vc.split_sentences("Bonjour ! Ça va ? Il fait beau… Mme. Martin vient")
    assert done == ["Bonjour !", "Ça va ?", "Il fait beau…"] and rest.strip() == "Mme. Martin vient"
    done, _ = vc.split_sentences("M. Dupont arrive. Il pleut. ")
    assert done == ["M. Dupont arrive.", "Il pleut."]
    assert vc.split_sentences("« C'est prêt. » Et après")[0] == ["« C'est prêt. »"]
    assert vc.split_sentences("version 2. the next")[0] == []                    # lower case after: not an end
    assert vc.split_sentences("No. That's wrong. ")[0] == ["No.", "That's wrong."]
    assert vc.rest_after("It's sunny. Take a hat.", "It's sunny.") == "Take a hat."
    assert vc.rest_after("It's sunny.", "Let me check.") == "It's sunny."          # a preamble: all of it is said


async def _deltas(pieces, gap=0.0):
    for kind, text, wait in pieces:
        await asyncio.sleep(wait if wait is not None else gap)
        yield kind, text


def _speak(pieces, **kw):
    said = []

    async def send(words, filler):
        said.append((words, filler))
    out = asyncio.run(vc.speak_as_it_comes(_deltas(pieces), send, filler="One moment.", **kw))
    return out, said


def test_the_first_sentence_is_said_as_soon_as_it_is_complete():
    (outcome, full, early, filler), said = _speak(
        [("delta", "It's sunny", 0), ("delta", " today. Take", 0), ("delta", " a hat.", 0),
         ("done", "It's sunny today. Take a hat.", 0)], filler_after=5)
    assert outcome == "ok" and full == "It's sunny today. Take a hat." and early == "It's sunny today."
    assert said == [("It's sunny today.", False)] and filler is False


def test_a_filler_once_when_nothing_comes_in_time_with_a_fake_clock():
    t = {"now": 0.0}

    def clock():
        return t["now"]

    async def deltas():
        await asyncio.sleep(0.01)
        t["now"] = 2.5                                 # past the filler time, nothing written yet
        await asyncio.sleep(0.01)
        yield "delta", "Done: the bins go out Thursday. "
        t["now"] = 4.0
        yield "done", "Done: the bins go out Thursday."
    said = []

    async def send(words, filler):
        said.append((words, filler))
    # The first wait (filler_after - now = 1.8 s) is cut short by moving the clock: wait for the filler deadline with a
    # real but tiny filler_after instead, so the test is fast; the fake clock decides that the time has come.
    out = asyncio.run(vc.speak_as_it_comes(deltas(), send, filler="One moment.", filler_after=0.005, clock=clock))
    assert said[0] == ("One moment.", True) and said[1] == ("Done: the bins go out Thursday.", False)
    assert len([s for s in said if s[1]]) == 1 and out[3] is True


def test_no_filler_when_the_answer_starts_in_time():
    _, said = _speak([("delta", "Yes. ", 0), ("done", "Yes.", 0.05)], filler_after=0.02)
    assert said == [("Yes.", False)]


def test_slow_failed_and_not_for_me():
    (outcome, words, *_), said = _speak([("delta", "x", 0.2)], wait=0.05, filler_after=10)
    assert (outcome, words) == ("slow", vc.SLOW)
    (outcome, words, *_), _ = _speak([("failed", "", 0)])
    assert (outcome, words) == ("failed", vc.FAILED)
    (outcome, words, early, _), said = _speak([("delta", "[not for me]. ", 0), ("done", "[not for me]", 0)], filler_after=10)
    assert said == [] and early == "" and words == "[not for me]"


def test_the_filler_words():
    assert vc.filler_for("en", False) == "One moment." and vc.filler_for("fr", False) == "Un instant."
    assert vc.filler_for("en", True) == "Let me think." and vc.filler_for("fr", True) == "Je réfléchis."


def test_streaming_is_off_unless_switched_on(monkeypatch):
    links = FakeLinks(FakeClient([ev("token", "It's sunny. "), ev("token", "Hat."), ev("run_completed", "It's sunny. Hat.")]))
    status, ctype, out = _post(_app(links), {"text": "weather?", "device_id": "pe1", "stream": True})
    assert status == 200 and ctype.startswith("application/json") and tts.unmark(out["speech"])[0] == "It's sunny. Hat."


def test_the_streamed_answer_comes_in_pieces(monkeypatch):
    monkeypatch.setenv(vc.STREAM_ENV, "1")
    t = vt.Timings(None)
    links = FakeLinks(FakeClient([ev("token", "It's sunny"), ev("token", " today. Take a hat"), ev("token", "."),
                                  ev("run_completed", "It's sunny today. Take a hat.")]))
    status, ctype, text = _post(_app(links, timings=t), {"text": "weather?", "device_id": "pe1", "stream": True}, raw=True)
    lines = [json.loads(x) for x in text.splitlines()]
    assert status == 200 and ctype.startswith("application/x-ndjson")
    assert [x["type"] for x in lines] == ["speech", "speech", "end"]
    assert [tts.unmark(x["speech"])[0] for x in lines[:2]] == ["It's sunny today.", "Take a hat."]
    assert tts.unmark(lines[0]["speech"])[1]                           # marked with the agent's voice
    assert tts.unmark(lines[2]["speech"])[0] == "It's sunny today. Take a hat." and lines[2]["continue"] is False
    assert "said" not in lines[2] and t.rows[-1]["stream"] is True and "first_s" in t.rows[-1]


def test_a_streamed_slow_answer_says_one_moment_first(monkeypatch):
    monkeypatch.setenv(vc.STREAM_ENV, "1")
    monkeypatch.setattr(vc, "FILLER_S", 0.02)
    links = FakeLinks(FakeClient([ev("token", "Sunny."), ev("run_completed", "Sunny.")], delay=0.06))
    _, _, text = _post(_app(links), {"text": "weather?", "device_id": "pe1", "stream": True}, raw=True)
    lines = [json.loads(x) for x in text.splitlines()]
    assert lines[0].get("filler") is True and tts.unmark(lines[0]["speech"])[0] == "One moment."
    assert tts.unmark(lines[1]["speech"])[0] == "Sunny." and lines[-1]["type"] == "end"


# ── the speaker voices read an answer as it comes ───────────────────────────────────────────────────────────────

def test_the_voices_read_each_sentence_as_it_comes():
    marked = tts.mark("One moment.", "en_GB-alan-medium") + " " * 50
    p = tts.Piece(None)
    assert p.add(marked, {}) == ["One moment."] and p.vid == "en_GB-alan-medium"
    assert p.add("It's sunny", {}) == []
    assert p.add(" today. Take a", {}) == ["It's sunny today."]
    assert p.add(" hat", {}) == [] and p.finish({}) == ["Take a hat"]
    assert tts.take_sentences("Bonjour ! Ça va ? fin") == (["Bonjour !", "Ça va ?"], "fin")


def test_the_voices_say_they_stream_only_when_switched_on(tmp_path):
    assert not tts.streaming_on({}) and tts.streaming_on({"TTS_STREAMING": "1"})
    (tmp_path / "logos").mkdir(exist_ok=True)
    (tmp_path / "logos" / tts_host.SETTINGS_FILE).write_text("TTS_BIND=192.0.2.20\nTTS_STREAMING=1\n")
    assert tts_host.settings({"XDG_CONFIG_HOME": str(tmp_path)})["streaming"] is True


# ── end-to-end times ────────────────────────────────────────────────────────────────────────────────────────────

def test_timing_records_keep_numbers_only_and_a_week(tmp_path):
    now = {"t": 1_000_000.0}
    t = vt.Timings(tmp_path / "t.jsonl", clock=lambda: now["t"])
    t.add({"path": "model", "agent": "household", "thinking": False, "answer_s": 4.0, "first_s": 1.8, "filler": True,
           "words": "never kept", "wake_s": 6.1})
    t.add({"path": "quick", "answer_s": 0.2})
    t.add({"path": "weird", "answer_s": 9999})
    assert "never kept" not in (tmp_path / "t.jsonl").read_text()
    assert t.rows[2]["path"] == "model" and "answer_s" not in t.rows[2]          # unknown path, nonsense time
    again = vt.Timings(tmp_path / "t.jsonl", clock=lambda: now["t"])
    assert len(again.rows) == 3
    now["t"] += 8 * 86400
    assert vt.Timings(tmp_path / "t.jsonl", clock=lambda: now["t"]).rows == []    # older than a week


def test_timing_summary_percentiles_and_metrics():
    t = vt.Timings(None, clock=lambda: 1_000_000.0)
    for s in (1, 2, 3, 4, 5, 6, 7, 8, 9, 10):
        t.add({"path": "model", "thinking": s > 8, "answer_s": float(s), "first_s": 1.0})
    t.add({"path": "quick", "answer_s": 0.1})
    out = t.summary()
    assert out["paths"]["model"]["answer_s"] == {"p50": 5.0, "p90": 9.0, "n": 10}
    assert out["paths"]["model_thinking"]["turns"] == 2 and out["paths"]["model_quick"]["turns"] == 8
    assert out["paths"]["quick"]["answer_s"]["p50"] == 0.1 and out["daily"][0]["turns"] == 10
    text = t.render()
    assert 'logos_voice_e2e_seconds_count{path="model",stage="answer",thinking="yes"} 2' in text
    assert 'logos_voice_e2e_seconds_bucket{path="quick",stage="answer",thinking="no",le="0.5"} 1' in text
    assert vt.pct([], 50) is None and vt.pct([3.0], 90) == 3.0


def test_stages_from_the_wake_word_and_speech_to_text():
    s = vt.stages(100.0, 101.5, 104.0, wake_at=95.0, heard={"at": 99.7, "speech": 2.4})
    assert s == {"answer_s": 4.0, "first_s": 1.5, "wake_s": 5.0, "stt_s": pytest.approx(0.3), "speech_s": 2.4}
    assert vt.stages(100.0, None, 102.0) == {"answer_s": 2.0, "first_s": 2.0}
    assert "wake_s" not in vt.stages(100.0, None, 101.0, wake_at=-1000.0)
    line = vt.log_line(vt.clean({"path": "model", "answer_s": 4.0, "first_s": 1.8, "filler": True}))
    assert line == "model, no thinking, first words 1.8s, answer 4.0s, filler said"


def test_a_turn_that_could_not_reach_the_agent_is_timed_as_down():
    class Down(FakeLinks):
        async def health(self, name):
            raise RuntimeError("not running")
    t = vt.Timings(None)
    _post(_app(Down(FakeClient([])), timings=t), {"text": "weather?", "device_id": "pe1"})
    assert t.rows[-1]["path"] == "down" and t.rows[-1]["outcome"] == "down"


def test_the_timings_endpoint_is_for_whoever_manages_logos(monkeypatch, tmp_path):
    from gateway import dashboard_api as d
    who = {"role": "user"}
    monkeypatch.setattr(d, "_user", lambda request: who)

    def make():
        a = web.Application()
        vt.register(a, path=tmp_path / vt.FILE)
        a["voice_timings"].add({"path": "model", "answer_s": 3.0})
        return a

    async def run():
        async with TestClient(TestServer(make())) as c:
            r1 = await c.get("/api/v2/voice/timings")
            who["role"] = "admin"
            r2 = await c.get("/api/v2/voice/timings?days=7")
            return r1.status, r2.status, await r2.json()
    s1, s2, body = asyncio.run(run())
    assert s1 == 403 and s2 == 200 and body["paths"]["model"]["answer_s"]["p50"] == 3.0
