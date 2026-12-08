"""At the speaker: a turn without thinking that called no tool, and says a house action was done or that it cannot
do one the agent has tools for, is asked once more, with thinking, in a fresh conversation (5 Dec)."""
import asyncio
import json
from datetime import datetime
from types import SimpleNamespace

import pytest

from gateway import claim_guard as cg
from gateway import presence, tts
from gateway import voice_converse as vc
from gateway import voice_timing as vt
from tests.unit.test_voice_converse import FakeLinks, ev
from tests.unit.test_voice_speed import _app, _post

HOME = {"name": "household", "role": "household", "house": {"domains": ["light", "scene", "vacuum"]}}
CLAIM = "Hoovering the hall now."
CANNOT = "I can't hoover the hall: I have no tool for that."


class Runs:
    """A fake agent client that answers each run with the next list of events."""

    def __init__(self, *runs):
        self.runs, self.started = list(runs), []

    async def start_run(self, text, **kw):
        self.started.append((text, kw))
        return f"run-{len(self.started)}"

    async def stream_events(self, run_id):
        for e in self.runs[int(run_id.split("-")[1]) - 1]:
            yield e


@pytest.fixture(autouse=True)
def _fresh(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    for name in ("LOGOS_VOICE_AGENT", vc.STREAM_ENV, cg.ENV, cg.RETRY_ENV):
        monkeypatch.delenv(name, raising=False)

    async def at_home(username, env=None, clock=None):
        return True
    monkeypatch.setattr(presence, "at_home", at_home)
    vc._chains.clear()
    yield
    vc._chains.clear()


@pytest.fixture
def notes(monkeypatch):
    got = []

    async def post_unbacked(app, agent, definition, heard, said, family, username="", retried=False, note=""):
        got.append((said, family, retried))
        return True
    monkeypatch.setattr(vc, "post_unbacked", post_unbacked)
    return got


def tool(name):
    return SimpleNamespace(type="tool_started", text="", tool=name, preview="", terminal=False)


def ask(client, body=None, timings=None, raw=False, definition=HOME):
    app = _app(FakeLinks(client), definition, timings=timings)
    status, _, out = _post(app, {"text": "tidy the hall floor for me", "device_id": "pe1", **(body or {})}, raw=raw)
    assert status == 200
    return app, out


def said(out):
    return tts.unmark(out["speech"])[0]


GOOD = [tool("mcp__house__clean_rooms"), ev("token", CLAIM), ev("run_completed", CLAIM)]


def test_a_claim_with_no_call_is_asked_once_more_with_thinking(notes, caplog):
    caplog.set_level("INFO")
    c, t = Runs([ev("run_completed", CLAIM)], GOOD), vt.Timings(None)
    app, out = ask(c, timings=t)
    assert said(out) == CLAIM and len(c.started) == 2
    (text1, kw1), (text2, kw2) = c.started
    assert text1 == text2                                                   # the same request
    assert vc.SHORT_RULE in kw1["instructions"] and vc.THINK_RULE not in kw1["instructions"]
    assert vc.THINK_RULE in kw2["instructions"] and vc.SHORT_RULE not in kw2["instructions"]
    assert kw2["session_id"] != kw1["session_id"] and out["conversation_id"] == kw2["session_id"]
    assert kw2["session_id"] == vc.session_for("household", "pe1")          # and the next turn goes on from there
    assert notes == [(CLAIM, "vacuum", True)]
    row = t.rows[-1]
    assert row["outcome"] == "ok" and row["thinking"] is True and row["retried"] is True
    assert "asked once more" in caplog.text and "Hoovering" not in caplog.text and "tidy" not in caplog.text


def test_a_refusal_of_something_the_agent_has_is_asked_once_more(notes):
    c = Runs([ev("run_completed", CANNOT)], GOOD)
    _, out = ask(c)
    assert said(out) == CLAIM and len(c.started) == 2 and notes == [(CANNOT, "vacuum", True)]


def test_a_refusal_of_something_it_has_no_tools_for_is_said(notes):
    c = Runs([ev("run_completed", CANNOT)], GOOD)
    _, out = ask(c, definition={"name": "household", "role": "household"})       # lights and scenes only
    assert said(out) == CANNOT and len(c.started) == 1 and notes == []


def test_a_refusal_after_a_call_is_said(notes):
    words = "I can't hoover the attic: it isn't one of the robot's rooms."
    c = Runs([tool("mcp__house__vacuum_status"), ev("run_completed", words)], GOOD)
    _, out = ask(c)
    assert said(out) == words and len(c.started) == 1


def test_only_once_and_then_the_honest_line(notes):
    c, t = Runs([ev("run_completed", CLAIM)], [ev("run_completed", CLAIM)], GOOD), vt.Timings(None)
    _, out = ask(c, timings=t)
    assert said(out) == cg.COULD_NOT and len(c.started) == 2
    assert notes == [(CLAIM, "vacuum", True), (CLAIM, "vacuum", False)] and t.rows[-1]["outcome"] == "unbacked"


def test_a_second_refusal_is_said_as_it_is(notes):
    c = Runs([ev("run_completed", CANNOT)], [ev("run_completed", CANNOT)])
    _, out = ask(c)
    assert said(out) == CANNOT and len(c.started) == 2


def test_a_turn_that_already_thinks_is_not_asked_again(notes):
    c = Runs([ev("run_completed", CLAIM)], GOOD)
    _, out = ask(c, body={"text": "take your time and tidy the hall floor"})
    assert said(out) == cg.COULD_NOT and len(c.started) == 1


def test_not_with_too_little_time_left(notes, monkeypatch):
    monkeypatch.setattr(vc, "RETRY_MIN_S", vc.WAIT_S + 1)
    c = Runs([ev("run_completed", CLAIM)], GOOD)
    _, out = ask(c)
    assert said(out) == cg.COULD_NOT and len(c.started) == 1


def test_switched_off(notes, monkeypatch):
    monkeypatch.setenv(cg.RETRY_ENV, "off")
    c = Runs([ev("run_completed", CLAIM)], GOOD)
    _, out = ask(c)
    assert said(out) == cg.COULD_NOT and len(c.started) == 1                 # the claim check stays on
    vc._chains.clear()
    c = Runs([ev("run_completed", CANNOT)], GOOD)
    _, out = ask(c)
    assert said(out) == CANNOT and len(c.started) == 1


def test_streamed_the_wrong_answer_is_never_spoken(notes, monkeypatch):
    monkeypatch.setenv(vc.STREAM_ENV, "1")
    for first in (CLAIM, CANNOT):
        vc._chains.clear()
        c = Runs([ev("token", first + " "), ev("run_completed", first)],
                 [tool("mcp__house__clean_rooms"), ev("token", CLAIM + " "), ev("token", "Back soon."),
                  ev("run_completed", CLAIM + " Back soon.")])
        _, text = ask(c, body={"stream": True}, raw=True)
        lines = [json.loads(x) for x in text.splitlines()]
        speech = [(tts.unmark(x["speech"])[0], bool(x.get("filler"))) for x in lines if x["type"] == "speech"]
        assert speech == [(vc.THINKING_FILLER["en"], True), (CLAIM, False), ("Back soon.", False)], first
        assert lines[-1]["type"] == "end" and len(c.started) == 2


def test_what_refuses():
    for words, families in (
            ("I can't hoover the hallway.", ["vacuum"]),
            ("I don't have a tool for the lights.", ["light"]),
            ("I’m unable to switch the heater plug.", ["switch"]),
            ("Je ne peux pas passer l'aspirateur.", ["vacuum"]),
            ("Can't you hoover the hall yourself?", []),
            ("The robot is docked.", []),
            ("I can't find that in the calendar.", []),
            ("Hoovering the hall now.", [])):
        assert cg.refuses(words) == families, words


def test_retry_for():
    done, none = cg.Seen(), cg.Seen()
    done.complete = none.complete = True
    done.see("mcp__house__vacuum_status")
    assert cg.retry_for(CLAIM, none) == "vacuum" and cg.retry_for(CLAIM, done) == "vacuum"     # status backs no claim
    assert cg.retry_for(CANNOT, none, ["vacuum"]) == "vacuum" and cg.retry_for(CANNOT, none, ["light"]) == ""
    assert cg.retry_for(CANNOT, done, ["vacuum"]) == ""                                        # it looked first
    assert cg.retry_for(CLAIM, cg.Seen()) == "" and cg.retry_for(CLAIM, None) == ""            # not seen to the end
    assert cg.retry_for(CLAIM, none, env={cg.RETRY_ENV: "off"}) == ""


def test_a_speaker_starts_afresh(tmp_path):
    env = {"XDG_STATE_HOME": str(tmp_path)}
    now = datetime(2026, 12, 5, 21, 0, 0)
    assert vc.session_for("household", "pe1", now, env) == "voice-household-pe1-20261205"
    vc.note_fresh("household", "pe1", env, at=datetime(2026, 12, 5, 20, 30, 5).timestamp())
    assert vc.session_for("household", "pe1", now, env) == "voice-household-pe1-20261205-r203005"
    assert vc.session_for("household", "pe2", now, env) == "voice-household-pe2-20261205"      # this speaker only
    vc.note_up("household", env, at=datetime(2026, 12, 5, 20, 45, 0).timestamp())              # the later one wins
    assert vc.session_for("household", "pe1", now, env) == "voice-household-pe1-20261205-r204500"
    assert vc.session_for("household", "pe1", datetime(2026, 12, 6, 9, 0), env) == "voice-household-pe1-20261206"


def test_counted_for_the_metrics():
    stats = vc.Stats()
    assert "retried" not in stats.render()
    stats.retried[("household", "vacuum")] = 3
    assert 'logos_voice_retried_total{agent="household",kind="vacuum"} 3' in stats.render()


# ── "there is no such light", said without looking (7 Dec) ─────────────────────────────────────────────────

DENIED = "I don't have any devices that control the balcony sun such as blinds or shades."
LOOKED = [tool("mcp_house_list_lights"), tool("mcp_house_set_lights"), ev("run_completed", "The balcony light is off now.")]


def test_a_house_request_answered_no_such_thing_without_a_tool_is_asked_once_more(notes):
    from gateway import request_record as rr
    c, t = Runs([ev("run_completed", DENIED)], LOOKED), vt.Timings(None)
    app = _app(FakeLinks(c), HOME, timings=t)

    def make():
        a = app()
        a[rr.KEY] = records
        return a
    records = rr.Records(None)
    status, _, out = _post(make, {"text": "Sun on the balcony? Turn it off.", "device_id": "pe1"})
    assert status == 200 and said(out) == "The balcony light is off now." and len(c.started) == 2
    (_, kw1), (_, kw2) = c.started
    assert cg.DENIED_NOTE not in kw1["instructions"] and cg.DENIED_NOTE in kw2["instructions"]
    assert vc.THINK_RULE in kw2["instructions"]
    assert notes == [(DENIED, cg.DENIED, True)] and t.rows[-1]["retried"] is True
    rec = records.rows[-1]
    assert rec["outcome"] == "answered" and rec["reason"] == rr.DENIED
    assert any(s.get("stage") == "agent" and s.get("reason") == rr.DENIED for s in rec["path"])


def test_no_such_thing_after_a_tool_call_or_for_a_non_house_question_is_said(notes):
    words = "There are no lights on the balcony."
    c = Runs([tool("mcp_house_list_lights"), ev("run_completed", words)], LOOKED)
    _, out = ask(c, body={"text": "is there a light on the balcony"})
    assert said(out) == words and len(c.started) == 1 and notes == []
    vc._chains.clear()
    words = "There are no meetings today."
    c = Runs([ev("run_completed", words)], LOOKED)
    _, out = ask(c, body={"text": "what is in my diary today"})
    assert said(out) == words and len(c.started) == 1 and notes == []


def test_a_streamed_denial_is_never_spoken(notes, monkeypatch):
    monkeypatch.setenv(vc.STREAM_ENV, "1")
    c = Runs([ev("token", DENIED + " "), ev("run_completed", DENIED)],
             [tool("mcp_house_set_lights"), ev("token", "The balcony light is off now. "),
              ev("run_completed", "The balcony light is off now.")])
    _, text = ask(c, body={"stream": True, "text": "turn off the balcony"}, raw=True)
    lines = [json.loads(x) for x in text.splitlines()]
    speech = [tts.unmark(x["speech"])[0] for x in lines if x["type"] == "speech"]
    assert DENIED not in speech and "The balcony light is off now." in speech and len(c.started) == 2
