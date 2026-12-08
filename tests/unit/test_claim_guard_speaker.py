"""At the speaker: an answer that says a house action was done, in a turn that sent none, is not said (4 Dec)."""
import asyncio
import json
from types import SimpleNamespace

import pytest

from gateway import claim_guard as cg
from gateway import presence, tts
from gateway import voice_converse as vc
from gateway import voice_timing as vt
from tests.unit.test_voice_converse import FakeClient, FakeLinks, ev
from tests.unit.test_voice_speed import _app, _post

HOUSEHOLD = {"name": "household", "role": "household"}
CLAIM = "Hoovering the hall now."


@pytest.fixture(autouse=True)
def _fresh(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.delenv("LOGOS_VOICE_AGENT", raising=False)
    monkeypatch.delenv(vc.STREAM_ENV, raising=False)
    monkeypatch.delenv(cg.ENV, raising=False)

    async def at_home(username, env=None, clock=None):
        return True
    monkeypatch.setattr(presence, "at_home", at_home)
    vc._chains.clear()
    yield
    vc._chains.clear()


@pytest.fixture
def notes(monkeypatch):
    got = []
    got_retried = []

    async def post_unbacked(app, agent, definition, heard, said, family, username="", retried=False, note=""):
        (got_retried if retried else got).append((agent, heard, said, family))     # asked once more first (5 Dec):
        return True                                                                # tests/unit/test_speaker_retry.py
    monkeypatch.setattr(vc, "post_unbacked", post_unbacked)
    return got


def tool(name, preview=""):
    return SimpleNamespace(type="tool_started", text="", tool=name, preview=preview, terminal=False)


def ask(events, body=None, timings=None, raw=False, definition=HOUSEHOLD):
    links = FakeLinks(FakeClient(events))
    app = _app(links, definition, timings=timings)
    status, _, out = _post(app, {"text": "tidy the hall floor for me", "device_id": "pe1", **(body or {})}, raw=raw)
    assert status == 200
    return app, out


def said(out):
    return tts.unmark(out["speech"])[0]


def test_a_claim_with_no_call_is_not_said(notes, caplog):
    caplog.set_level("INFO")
    t = vt.Timings(None)
    app, out = ask([ev("token", CLAIM), ev("run_completed", CLAIM)], timings=t)
    assert said(out) == cg.COULD_NOT and out["continue"] is False
    assert t.rows[-1]["outcome"] == "unbacked" and t.rows[-1]["path"] == "model"
    assert notes == [("household", "tidy the hall floor for me", CLAIM, "vacuum")]
    assert "said a vacuum action was done with no such call" in caplog.text
    assert "Hoovering" not in caplog.text and "tidy" not in caplog.text                 # never the words


def test_a_claim_after_only_looking_is_not_said_either(notes):
    _, out = ask([tool("mcp__house__vacuum_status"), ev("run_completed", "Already sending it — hoovering the hall as we speak.")])
    assert said(out) == cg.COULD_NOT and notes[0][3] == "vacuum"


def test_a_claim_with_its_call_is_said(notes):
    t = vt.Timings(None)
    _, out = ask([tool("mcp__house__clean_rooms"), ev("token", CLAIM), ev("run_completed", CLAIM)], timings=t)
    assert said(out) == CLAIM and notes == [] and t.rows[-1]["outcome"] == "ok"
    _, out = ask([tool("mcp__house__set_lights"), ev("run_completed", "Done, hall lights off.")])
    assert said(out) == "Done, hall lights off." and notes == []


def done(name, preview, failed=False):
    return SimpleNamespace(type="tool_failed" if failed else "tool_completed", text="", tool=name, preview=preview,
                           terminal=False)


def test_a_claim_whose_command_failed_is_not_said(notes):
    """5 Dec: the house service said "Not done", or the run marked the call failed: the claim is not said."""
    _, out = ask([tool("mcp__house__clean_rooms"), done("mcp__house__clean_rooms", '{"result": "Not done: The robot '
                 'vacuum is on its dock already."}'), ev("run_completed", CLAIM)])
    assert said(out) == cg.COULD_NOT and notes[-1][3] == "vacuum"
    vc._chains.clear()
    _, out = ask([tool("mcp__house__set_lights"), done("mcp__house__set_lights", "", failed=True),
                  ev("run_completed", "Done, hall lights off.")])
    assert said(out) == cg.COULD_NOT and notes[-1][3] == "light"
    vc._chains.clear()
    _, out = ask([tool("mcp__house__set_lights"), done("mcp__house__set_lights", '{"result": "{\\"done\\": \\"off\\"}"}'),
                  ev("run_completed", "Done, hall lights off.")])
    assert said(out) == "Done, hall lights off."


def test_an_answer_that_claims_nothing_is_untouched(notes):
    for words in ("The robot is docked and fully charged.", "I can't do that: the robot is not answering.",
                  "Which room would you like cleaned?", "It's twenty past nine."):
        vc._chains.clear()
        _, out = ask([ev("token", words), ev("run_completed", words)])
        assert said(out) == words, words
    assert notes == []


def test_when_the_turns_events_were_not_seen_to_the_end_it_is_said_and_logged(notes, caplog):
    caplog.set_level("INFO")
    _, out = ask([ev("token", CLAIM)])                         # the stream ended without run_completed
    assert said(out) == CLAIM and notes == []
    assert "tool calls are not known" in caplog.text and "Hoovering" not in caplog.text


def test_in_french(notes):
    words = "J'ai lancé l'aspirateur dans le couloir."
    _, out = ask([ev("run_completed", words)], body={"text": "passe un coup dans le couloir s'il te plaît"})
    assert said(out) == cg.COULD_NOT_FR and notes and notes[0][3] == "vacuum"


def test_switched_off(notes, monkeypatch):
    monkeypatch.setenv(cg.ENV, "off")
    _, out = ask([ev("token", CLAIM), ev("run_completed", CLAIM)])
    assert said(out) == CLAIM and notes == []


def test_a_fault_in_the_check_never_mutes_the_speaker(notes, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("x")
    monkeypatch.setattr(cg, "unbacked", boom)
    _, out = ask([ev("token", CLAIM), ev("run_completed", CLAIM)])
    assert said(out) == CLAIM


def lines_of(text):
    return [json.loads(x) for x in text.splitlines()]


def test_streamed_a_claim_with_no_call_is_never_spoken(notes, monkeypatch):
    monkeypatch.setenv(vc.STREAM_ENV, "1")
    _, text = ask([ev("token", "Hoovering the hall now. "), ev("token", "Back in ten minutes."),
                   ev("run_completed", "Hoovering the hall now. Back in ten minutes.")], body={"stream": True}, raw=True)
    lines = lines_of(text)
    spoken = [tts.unmark(x["speech"])[0] for x in lines if x["type"] == "speech" and not x.get("filler")]
    assert spoken == [cg.COULD_NOT] and lines[-1]["type"] == "end" and lines[-1]["continue"] is False
    assert notes and notes[0][3] == "vacuum"


def test_streamed_a_claim_after_its_call_is_spoken_at_once(notes, monkeypatch):
    monkeypatch.setenv(vc.STREAM_ENV, "1")
    _, text = ask([tool("mcp__house__clean_rooms"), ev("token", "Hoovering the hall now. "), ev("token", "Back in ten minutes."),
                   ev("run_completed", "Hoovering the hall now. Back in ten minutes.")], body={"stream": True}, raw=True)
    spoken = [tts.unmark(x["speech"])[0] for x in lines_of(text) if x["type"] == "speech" and not x.get("filler")]
    assert spoken == ["Hoovering the hall now.", "Back in ten minutes."] and notes == []


def test_streamed_anything_else_is_spoken_as_it_comes(notes, monkeypatch):
    monkeypatch.setenv(vc.STREAM_ENV, "1")
    _, text = ask([ev("token", "The robot is docked. "), ev("token", "Its battery is full."),
                   ev("run_completed", "The robot is docked. Its battery is full.")], body={"stream": True}, raw=True)
    spoken = [tts.unmark(x["speech"])[0] for x in lines_of(text) if x["type"] == "speech" and not x.get("filler")]
    assert spoken == ["The robot is docked.", "Its battery is full."] and notes == []


def test_the_first_sentence_waits_only_for_a_claim_no_call_backs():
    async def run(pieces, seen):
        sent = []

        async def deltas():
            for p in pieces:
                yield p

        async def send(words, filler):
            sent.append(words)
        out = await vc.speak_as_it_comes(deltas(), send, filler="One moment.", filler_after=60, seen=seen)
        return sent, out

    sent, out = asyncio.run(run([("delta", "Hoovering the hall now. "), ("delta", "Done soon."),
                                 ("done", "Hoovering the hall now. Done soon.")], cg.Seen()))
    assert sent == [] and out[:3] == ("ok", "Hoovering the hall now. Done soon.", "")
    sent, _ = asyncio.run(run([("tool", ("clean_rooms", "")), ("delta", "Hoovering the hall now. "),
                               ("done", "Hoovering the hall now.")], cg.Seen()))
    assert sent == ["Hoovering the hall now."]
    sent, _ = asyncio.run(run([("tool", ("clean_rooms", "")), ("tool_failed", ("clean_rooms", "")),
                               ("delta", "Hoovering the hall now. "), ("done", "Hoovering the hall now.")], cg.Seen()))
    assert sent == []                                                  # its command failed: the end of the turn decides
    sent, _ = asyncio.run(run([("delta", "Hoovering the hall now. "), ("done", "Hoovering the hall now.")], None))
    assert sent == ["Hoovering the hall now."]                         # no evidence kept: as before


def test_the_note_for_the_chat_goes_by_the_quick_commands_hand_over(monkeypatch):
    monkeypatch.setattr(vc, "UNBACKED_NOTE_AFTER_S", 0)
    posts = []
    fast = SimpleNamespace(queue_post=lambda agent, heard, answer, who="", hold=False: posts.append((agent, heard, answer, who, hold)))
    definition = {"name": "household", "matrix": {"home_room": "!room:example.org", "enabled": True}}
    from gateway import matrix_host
    monkeypatch.setattr(matrix_host, "uses_matrix", lambda d: True)
    ok = asyncio.run(vc.post_unbacked({"fast_home": fast}, "household", definition, "hoover the hall", CLAIM, "vacuum"))
    assert ok and posts == [("household", "hoover the hall", cg.chat_note(CLAIM, "vacuum"), "", False)]
    assert not asyncio.run(vc.post_unbacked({}, "household", definition, "hoover the hall", CLAIM, "vacuum"))
    assert not asyncio.run(vc.post_unbacked({"fast_home": fast}, "household", {"name": "household"}, "hoover the hall", CLAIM, "vacuum"))


def test_counted_for_the_metrics():
    stats = vc.Stats()
    assert "unbacked" not in stats.render()
    stats.unbacked[("household", "vacuum")] = 2
    assert 'logos_voice_unbacked_total{agent="household",kind="vacuum"} 2' in stats.render()
