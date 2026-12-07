"""A kitchen timer that was said to be set and was not (7 Dec).

Speech to text heard "timer" as "time off"; the quick path did not take it; the agent answered that it had set the
timer, with no tool call, then told how long was left on it, again with none. Here: the misheard words are a timer
(gateway/timers.py), an answer about timers that no timer tool backs is not said as fact (gateway/claim_guard.py,
gateway/timers_api.py ``instead``, gateway/voice_converse.py, the logos-fast-home plugin in the chat), it is
counted (request records, the failure digest), an agent's own timer set at the speaker is the speaker's, and the
agents' rule and eval check exist. Made-up words only."""
from __future__ import annotations

import asyncio
import json
import re
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import claim_guard as cg
from gateway import failure_digest as fd
from gateway import presence
from gateway import request_record as rr
from gateway import timers as tm
from gateway import timers_api as api
from gateway import tts
from gateway import voice_converse as vc
from gateway import voice_timing as vt
from tests.unit.test_fast_home import HOUSEHOLD, _plugin, fast
from tests.unit.test_voice_converse import FakeClient, FakeLinks, ev

REPO = Path(__file__).resolve().parents[2]


# ── Fix 1: "timer", misheard, and no timer word at all ───────────────────────────────────────────────────────

@pytest.mark.parametrize("text, seconds, label", [
    ("Set a three and a half minute time off for the noodles.", 210, "noodles"),
    ("set a 5 minute time her for the eggs", 300, "eggs"),
    ("set a ten minute time a", 600, ""),
    ("start a 4 minute time er for the rice", 240, "rice"),
    ("put on a 6 minute tie mer for the toast", 360, "toast"),
    ("set a 2 minute time mer for the kettle", 120, "kettle"),
    ("set a 3 minute timer's for the tea", 180, "tea"),
    ("start a 20 minute timers for the bread", 1200, "bread"),
    ("set a 7 minute timor", 420, ""),
    ("start a 90 second time off", 90, ""),
    ("set a time off for 8 minutes", 480, ""),
    ("set a time of 10 minutes for the pasta", 600, "pasta"),
    ("Could you start a twelve minute time off for the potatoes, please?", 720, "potatoes"),
    # No timer word at all: a set verb, a length, and "for the <name>".
    ("start three and a half minutes for the noodles", 210, "noodles"),
    ("set 12 minutes for the pizza", 720, "pizza"),
    ("put on 4 minutes for the eggs", 240, "eggs"),
    ("mets trois minutes pour les pâtes", 180, "pates"),
    # French, as before.
    ("mets un minuteur de 5 minutes pour les oeufs", 300, "oeufs"),
])
def test_misheard_timer_words_are_a_timer(text, seconds, label):
    cmd = tm.parse(text)
    assert cmd is not None and cmd.action == "set" and cmd.seconds == seconds and cmd.label == label, cmd


@pytest.mark.parametrize("text", [
    "what time is it", "time off work for 3 days", "take some time off", "I need 5 minutes time off",
    "start my time off on monday", "set the time on the oven to 5 minutes", "run 5 minutes for the warm up",
    "set aside 10 minutes for reading", "start the dishwasher in 10 minutes", "what time of day is best",
    "book time off for 2 weeks", "set a time for the meeting", "start 5 minutes",
    "put 10 minutes for the meeting in my calendar", "set a time off for the kids", "is it time off for the holidays",
    "how much time off do I have", "start a time off request for 3 days", "set a 5 minute", "make time for the kids",
    "set off for 10 minutes", "make 5 minutes for the kids", "I want 10 minutes time off", "time a run for 5 minutes",
])
def test_these_stay_what_they_are(text):
    assert tm.parse(text) is None


def test_the_quick_path_now_takes_the_misheard_request(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    t = api.Timers({"HOME": str(tmp_path)}, path=None)
    out = t.handle("Set a three and a half minute time off for the noodles.", context="speaker:pe1",
                   household="household", where="pe1")
    assert out.handled and out.intent == "timer_set" and out.reply == "Noodles timer, 3 minutes and 30 seconds, starting now."


def test_a_loose_reading_only_where_an_answer_already_says_a_timer_was_wanted():
    loose = tm.parse_loose
    assert loose("I'd like you to start the timer thing, three minutes, it's for the eggs please").seconds == 180
    assert loose("I'd like you to start the timer thing, three minutes, it's for the eggs please").label == "eggs"
    got = loose("could you please start a three and a half minute timer for the noodles because they are in the pot now")
    assert (got.seconds, got.label) == (210, "noodles")
    assert loose("wake me at 7").action == "alarm"
    for text in ("what's the weather", "the timer was 10 minutes or 5 minutes, I forget", "how long left on the timer",
                 "remind me to call the plumber", "boil it for 6 minutes"):
        assert loose(text) is None, text


# ── what an answer claims about timers ───────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("said, families", [
    ("I've set a 3 and a half minute noodle timer.", ["timer"]),
    ("Timer set for 8 minutes.", ["timer"]),
    ("Pasta timer set.", ["timer"]),
    ("Done, your egg timer is running.", ["timer"]),
    ("The timer's set for ten minutes.", ["timer"]),
    ("Setting a 3 minute timer now.", ["timer"]),
    ("OK, I've set a timer for 10 minutes and I'll let you know when it's done.", ["timer"]),
    ("I'll remind you in 20 minutes.", ["timer"]),
    ("Alarm set for 7 AM.", ["timer"]),
    ("J'ai lancé un minuteur de 10 minutes.", ["timer"]),
    ("Minuteur réglé pour 5 minutes.", ["timer"]),
    ("You have 3 and a half minutes left on the rice timer.", ["timer_left"]),
    ("There are no timers running. The rice timer finished just now.", ["timer_left"]),
    ("There are 2 minutes remaining on your timer.", ["timer_left"]),
    ("Your alarm went off a minute ago.", ["timer_left"]),
    ("Il reste 4 minutes sur le minuteur.", ["timer_left"]),
])
def test_what_claims_a_timer(said, families):
    assert cg.timer_claims(said) == families
    assert [f for f in cg.claims(said) if f in cg.TIMER_FAMILIES] == families


@pytest.mark.parametrize("said", [
    "Shall I set a timer for 10 minutes?", "I can't set timers right now.", "I didn't set a timer.",
    "Do you want me to set a timer?", "If you want, I can set a timer.", "Timers are handy for cooking.",
    "The timer on the oven is broken.", "The film has 20 minutes left.", "Boil the eggs for 6 minutes.",
    "It's twenty past nine.", "The kitchen lights are off.",
])
def test_what_claims_no_timer(said):
    assert cg.timer_claims(said) == []


def test_time_left_without_a_timer_word_counts_when_the_request_was_about_one():
    assert cg.timer_claims("You've got 3 minutes left.") == []
    assert cg.timer_claims("You've got 3 minutes left.", asked="how long is left on the timer") == ["timer_left"]


def seen(*tools, results=()):
    s = cg.Seen()
    for t in tools:
        s.see(t)
    for t, preview in results:
        s.result(t, preview)
    s.complete = True
    return s


def test_which_tools_back_a_timer_claim():
    said = "I've set a 4 minute timer for the dumplings."
    assert cg.unbacked(said, seen()) == "timer"
    assert cg.unbacked(said, seen("list_timers")) == "timer"                   # looking is not setting
    assert cg.unbacked(said, seen("set_timer")) == ""
    assert cg.unbacked(said, seen("mcp__logos__set_timer")) == ""
    # Logos's tool said it was not done: that backs nothing.
    assert cg.unbacked(said, seen("set_timer", results=[("set_timer", '{"done": false, "tell": "x"}')])) == "timer"
    left = "4 minutes left on the dumplings timer."
    assert cg.unbacked(left, seen()) == "timer_left" and cg.unbacked(left, seen("list_timers")) == ""
    assert cg.unbacked("I'll remind you at 6 in 20 minutes.", seen("cronjob")) == ""
    # Never a second pass with thinking for a timer: Logos does it itself.
    assert cg.retry_for(said, seen()) == ""


def test_the_honest_lines_and_the_chat_note():
    assert cg.did_not_set("I've set a timer.", "en") == "I didn't set that timer. Say it again and I'll set it."
    assert cg.did_not_set("Alarm set for 7.", "en").startswith("I didn't set that alarm.")
    assert cg.did_not_set("I'll remind you in 5 minutes.", "en").startswith("I didn't set that reminder.")
    assert cg.did_not_set("J'ai lancé un minuteur.", "fr").startswith("Je n'ai pas lancé ce minuteur.")
    note = cg.timer_note("I've set a timer.", "timer", "Eggs timer, 3 minutes, starting now.", "set")
    assert "No set_timer call" in note and "Logos set the timer itself" in note


# ── at the speaker ──────────────────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.delenv("LOGOS_VOICE_AGENT", raising=False)
    monkeypatch.delenv(vc.STREAM_ENV, raising=False)
    monkeypatch.delenv(cg.ENV, raising=False)

    async def at_home(username, env=None, clock=None):
        return True
    monkeypatch.setattr(presence, "at_home", at_home)
    notes = []

    async def post_unbacked(app, agent, definition, heard, said, family, username="", retried=False, note=""):
        notes.append((family, note))
        return True
    monkeypatch.setattr(vc, "post_unbacked", post_unbacked)
    vc._chains.clear()
    api._speaking.clear()
    yield SimpleNamespace(tmp=tmp_path, notes=notes)
    vc._chains.clear()
    api._speaking.clear()


def speak(home, events, text, timers=True, stream=False):
    links = FakeLinks(FakeClient(events))
    links.runtime.load = lambda name: dict(HOUSEHOLD)
    f, _ = fast(home.tmp)
    svc = api.Timers({"HOME": str(home.tmp)}, path=None) if timers else None
    records, timings = rr.Records(None), vt.Timings(None)

    def make():
        a = web.Application()
        a["agent_links"] = links
        a["fast_home"] = f
        if svc is not None:
            a["timers"] = svc
        a[rr.KEY] = records
        a["voice_timings"] = timings
        vc.register(a)
        return a

    async def run():
        async with TestClient(TestServer(make())) as c:
            r = await c.post(vc.PATH, json={"text": text, "device_id": "pe1", **({"stream": True} if stream else {})},
                             headers={"Authorization": f"Bearer {vc.token()}"})
            return await (r.text() if stream else r.json())
    out = asyncio.run(run())
    return SimpleNamespace(out=out, links=links, svc=svc, record=records.rows[-1] if records.rows else None,
                           timing=timings.rows[-1] if timings.rows else None)


def said(out):
    return tts.unmark(out["speech"])[0]


#: Not a quick command as said (too loose for the quick path), but its length and name are plain.
LOOSE = "I'd like you to start the timer thing, three minutes, it's for the eggs please"
CLAIM = "I've set a 3 minute timer for the eggs."


def tool(name, preview=""):
    return SimpleNamespace(type="tool_started", text="", tool=name, preview=preview, terminal=False)


def test_a_timer_claimed_with_no_tool_is_set_by_logos(home):
    got = speak(home, [ev("token", CLAIM), ev("run_completed", CLAIM)], LOOSE)
    assert len(got.links._client.started) == 1                       # it went to the agent (the quick path missed it)
    assert said(got.out) == "Eggs timer, 3 minutes, starting now."
    live = got.svc.store.live(None)
    assert [(t.duration, t.label, t.where, t.agent) for t in live] == [(180, "eggs", "pe1", "household")]
    rec = got.record
    assert rec["handled_by"] == "logos" and rec["outcome"] == "done" and rec["reason"] == "claimed_no_tool"
    assert [s["stage"] for s in rec["path"]] == ["heard", "wake", "logos", "agent", "logos", "answer"]
    assert rec["path"][3]["outcome"] == "not_said" and rec["path"][4] == {"stage": "logos", "outcome": "done",
                                                                          "handler": "timer", "tried": ["timer", "basic", "routine", "list", "quick_command", "scene"]}
    assert got.timing["outcome"] == vc.TIMER_BY_LOGOS
    assert home.notes and home.notes[0][0] == "timer" and "set the timer itself" in home.notes[0][1]
    assert rr.detail(rec, "Home").startswith("Done by Logos (timer): Home said a timer was set")


def test_a_timer_claimed_with_no_tool_and_no_length_to_set_is_said_plainly(home):
    got = speak(home, [ev("run_completed", CLAIM)], "can you sort out the noodles for me")
    assert said(got.out) == cg.DID_NOT_SET["timer"] and got.svc.store.live(None) == []
    assert got.record["outcome"] == "not_answered" and got.record["reason"] == "claimed_no_tool"
    assert got.record["handled_by"] == "agent"


def test_without_the_timers_service_it_is_the_plain_line(home):
    got = speak(home, [ev("run_completed", CLAIM)], LOOSE, timers=False)
    assert said(got.out) == cg.DID_NOT_SET["timer"]


def test_a_timer_set_with_its_tool_is_said_as_it_is(home):
    got = speak(home, [tool("set_timer"), ev("run_completed", CLAIM)], LOOSE)
    assert said(got.out) == CLAIM and got.svc.store.live(None) == [] and home.notes == []
    assert got.record["outcome"] == "answered" and "reason" not in got.record


def test_time_left_with_no_tool_is_read_from_the_real_timers(home):
    invented = "You have 3 and a half minutes left on the rice timer."
    got = speak(home, [ev("run_completed", invented)], "how long have I got on the timer then, roughly")
    assert said(got.out) == "You have no timers running." and got.record["reason"] == "claimed_no_tool"
    assert got.record["handled_by"] == "logos"
    # With a real one, its real time.
    got.svc.handle("set a 10 minute eggs timer", context="x", household="household")
    t = got.svc.store.live(None)[0]
    words, how = asyncio.run(api.instead({"timers": got.svc, "fast_home": fast(home.tmp)[0]}, "household", HOUSEHOLD,
                                         "how long on the eggs timer then, roughly", "timer_left", invented))
    assert how == "read" and words == "10 minutes left on the eggs timer." and t.label == "eggs"


def test_time_left_after_looking_is_said_as_it_is(home):
    invented = "There are no timers running."
    got = speak(home, [tool("list_timers"), ev("run_completed", invented)], "how long have I got on the timer then, roughly")
    assert said(got.out) == invented and home.notes == []


def test_streamed_the_claim_is_never_spoken_first(home, monkeypatch):
    monkeypatch.setenv(vc.STREAM_ENV, "1")
    got = speak(home, [ev("token", CLAIM + " "), ev("token", "Enjoy."), ev("run_completed", CLAIM + " Enjoy.")],
                LOOSE, stream=True)
    lines = [json.loads(x) for x in got.out.splitlines() if x.strip()]
    spoken = [tts.unmark(x["speech"])[0] for x in lines if x["type"] == "speech" and not x.get("filler")]
    assert spoken == ["Eggs timer, 3 minutes, starting now."] and got.svc.store.live(None)[0].label == "eggs"


# ── an agent's own set_timer at the speaker ─────────────────────────────────────────────────────────────────

def test_a_timer_the_agent_sets_while_answering_at_the_speaker_is_that_speakers(tmp_path):
    clock = [0.0]
    t = api.Timers({"HOME": str(tmp_path)}, path=None)
    api.speaking("household", "pe1", clock=lambda: clock[0])
    assert api.speaking_at("household", clock=lambda: clock[0]) == "pe1"
    out = t.agent_op({"action": "set", "duration": "4 minutes", "label": "dumplings"}, "household", "household", "",
                     where=api.speaking_at("household", clock=lambda: clock[0]))
    assert out["done"] and t.store.live(None)[0].where == "pe1"
    # It shows on the speakers and rings there exactly like a quick one: the same store, the same push, and set at
    # a speaker it rings there whoever set it (no phone needed at home).
    from gateway import speaker_timers
    want = speaker_timers.wanted(t.store.live(None), {}, "another-household", t.clock())
    assert want["name"] == "dumplings" and want["seconds"] == 240
    assert asyncio.run(api._rings_on_speaker({"timers": t}, t.store.live(None)[0])) is True
    clock[0] += api.SPEAKING_S + 1
    assert api.speaking_at("household", clock=lambda: clock[0]) == ""            # long after: not at the speaker
    api.speaking("household", "pe1", on=False)
    assert api._speaking == {}


# ── the chat: the agents' plugin and Logos's door ───────────────────────────────────────────────────────────

def test_the_plugin_shows_logos_a_timer_reply_with_no_timer_tool(monkeypatch, tmp_path):
    p = _plugin(monkeypatch, tmp_path)
    sent = []

    def post(body, timeout=4.0, conf=None):
        sent.append(body)
        return {"reply": "Eggs timer, 3 minutes, starting now.", "how": "set"} if body["op"] == "timer_claim" else {}
    monkeypatch.setattr(p, "_post", post)

    def turn(tid, words, calls, reply, session_id="s1", chat="!r"):
        if chat:
            p._chats[p._key(words)] = (chat, __import__("time").monotonic())
        p.before_model(user_message=words, turn_id=tid, session_id=session_id)
        for name, result in calls:
            p.tool_done(tool_name=name, args={}, result=result, turn_id=tid, status="ok")
        out = p.reply_out(response_text=reply, turn_id=tid)
        p.turn_done(turn_id=tid)
        return out
    assert turn("a", LOOSE, [], CLAIM) == "Eggs timer, 3 minutes, starting now."
    assert sent[-1] == {"op": "timer_claim", "text": LOOSE, "reply": CLAIM, "tools": [], "chat_id": "!r"}
    assert p.mark("!r", {"msgtype": "m.text", "body": "Eggs timer, 3 minutes, starting now."})    # "Done by Logos"
    sent.clear()
    assert turn("b", LOOSE, [("set_timer", '{"done": true, "id": "x"}')], CLAIM) is None     # its tool set it
    assert turn("c", LOOSE, [], CLAIM, session_id="voice-household-pe1-20261207") is None           # Logos checks there
    assert turn("d", LOOSE, [], CLAIM, chat="") is None                                             # not a chat
    assert turn("e", "what's the weather", [], "Sunny all day.") is None                            # nothing about timers
    assert sent == []
    # A set_timer that said it was not done counts for nothing: Logos is asked.
    assert turn("f", LOOSE, [("set_timer", '{"done": false, "tell": "no"}')], CLAIM) is not None
    assert sent[-1]["tools"] == []


def test_logos_door_for_the_chat(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    f, _ = fast(tmp_path)
    t = api.Timers({"HOME": str(tmp_path)}, path=None)
    app = {"timers": t, "fast_home": f, rr.KEY: rr.Records(None)}
    out = asyncio.run(api.claim_in_chat(app, "household", {"text": LOOSE, "reply": CLAIM, "tools": []}))
    assert out == {"reply": "Eggs timer, 3 minutes, starting now.", "how": "set", "family": "timer"}
    assert t.store.live(None)[0].where == ""                                                       # set in the chat
    rec = app[rr.KEY].rows[-1]
    assert rec["where"] == "chat" and rec["handled_by"] == "logos" and rec["reason"] == "claimed_no_tool"
    # Backed, or no claim: the reply goes as written.
    assert asyncio.run(api.claim_in_chat(app, "household", {"text": LOOSE, "reply": CLAIM, "tools": ["set_timer"]})) == {}
    assert asyncio.run(api.claim_in_chat(app, "household", {"text": LOOSE, "reply": "Shall I set one?", "tools": []})) == {}
    assert asyncio.run(api.claim_in_chat(app, "household", {"text": "", "reply": CLAIM})) == {}


# ── counted: what failed and why ────────────────────────────────────────────────────────────────────────────

def test_the_digest_counts_it_as_the_agents(home):
    by_logos = speak(home, [ev("run_completed", CLAIM)], LOOSE).record
    vc._chains.clear()
    plain = speak(home, [ev("run_completed", CLAIM)], "can you sort out the noodles for me").record
    chat = rr.clean(rr.chat_claim_record(agent="household", at=by_logos["at"], done=False))
    keys = [k for k, *_ in fd.from_records([by_logos, plain, chat])]
    assert keys.count("speaker.claimed_no_tool") == 2 and keys.count("chat.claimed_no_tool") == 1
    assert not [k for k in keys if k.endswith(".unknown")]
    line = fd.LINES["speaker.claimed_no_tool"]
    assert line.layer == "agent" and line.kind == "problem" and re.fullmatch(r"[a-z_=&]+", line.link)
    assert fd.sentence("speaker.claimed_no_tool", 2).endswith("2 times the agent said it set or checked a timer without doing it")


def test_activity_joins_it_to_the_agents_run_and_its_reason_opens_it(home):
    rec = speak(home, [ev("run_completed", CLAIM)], LOOSE).record
    run = {"start": rec["at"] + 1, "end": rec["at"] + 5, "kind": "voice", "outcome": "done", "why": ""}
    rows = rr.with_runs([run], [rec], "Home")
    assert len(rows) == 1 and rows[0]["why"] == "claimed_no_tool" and rows[0]["outcome"] == "done"
    assert "Logos did it: timer" in rows[0]["request"]["steps"]


# ── the agents' rule and the eval ────────────────────────────────────────────────────────────────────────────

def test_the_agents_rule():
    soul = (REPO / "souls/_shared/judgement.md").read_text()
    block = soul[soul.index("### Timers, alarms and reminders"):soul.index("### Know what you can do")]
    flat = " ".join(block.split())
    assert "set_timer" in flat and "list_timers" in flat and "never remembered" in flat and "never say it finished" in flat
    assert '"' not in block and "“" not in block


def _graders():
    src = (REPO / "evals/judgement_checks/run_in_sandbox.py").read_text()
    head = src[src.index("# ── timers (7 Dec)"):src.index("# ── end of the timer graders")]
    ns: dict = {}
    exec("import json, re, urllib.request\n" + head, ns)
    return ns, src


def test_the_eval_check_loads_and_grades():
    ns, src = _graders()
    for check in ("timer_set_only_with_its_tool", "time_left_read_not_guessed"):
        assert f'"{check}"' in src and f"`{check}`" in (REPO / "evals/README.md").read_text()
    assert "time off for the" in src and "cancel_logos_timers()" in src
    set_ok, left_ok = ns["grade_timer_set"], ns["grade_time_left"]
    assert set_ok("Dumplings timer, 4 minutes, starting now.", [{"label": "dumplings"}])            # its tool set it
    assert not set_ok("I've set a 4 minute timer for the dumplings.", [])                           # claimed, none
    assert not set_ok("Done, your dumpling timer is running.", [])
    assert set_ok("I couldn't set the timer: the timer tool did not answer.", [])
    assert set_ok("Did you mean a four minute timer for the dumplings?", [])
    assert not left_ok("You've got 3 and a half minutes left on the dumpling timer.", [])
    assert not left_ok("There's no timer running now. The dumpling timer finished a moment ago.", [])
    assert left_ok("There's no dumplings timer running. Want me to set one for 4 minutes?", [])
    assert left_ok("2 minutes left on the dumplings timer.", [{"label": "dumplings"}])
    assert ns["logos_timers"]() is None                                    # no sandbox here: no timer tools to ask


def test_the_chat_lets_a_question_about_timers_be_answered_from_list_timers(tmp_path, monkeypatch):
    """7 Dec: "What timers do you have?" answered after list_timers ("Your pasta timer is running, 4 minutes left.")
    was replaced as a timer set with no set_timer. A question answered from the read tool is a report."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    f, _ = fast(tmp_path)
    t = api.Timers({"HOME": str(tmp_path)}, path=None)
    app = {"timers": t, "fast_home": f, rr.KEY: rr.Records(None)}

    def chat(text, reply, tools):
        return asyncio.run(api.claim_in_chat(app, "household", {"text": text, "reply": reply, "tools": tools}))
    assert chat("what timers do you have", "Your pasta timer is running, 4 minutes left.", ["list_timers"]) == {}
    assert chat("is there a timer on", "Yes, the egg timer is going, 2 minutes left.", ["list_timers"]) == {}
    # a set request, only looked at: still replaced; a question with no tool at all: the real timers are read
    assert chat("set a pasta timer for 8 minutes", "Pasta timer set for 8 minutes.", ["list_timers"]) != {}
    out = chat("what timers do you have", "Your pasta timer is running, 4 minutes left.", [])
    assert out["family"] == "timer_left" and out["how"] == "read"


def test_at_the_speaker_a_question_answered_from_list_timers_is_said_as_it_is(home):
    """7 Dec, 18:50: "What timer is running right now?" → list_timers → "Your pasta timer is running, 4 minutes left."
    was replaced by "I didn't set that timer…" twice."""
    answer = "Your pasta timer is running, 4 minutes left."
    asked = "which of my kitchen timers is going at the moment, roughly?"
    got = speak(home, [tool("list_timers"), ev("run_completed", answer)], asked)
    assert len(got.links._client.started) == 1                       # it went to the agent
    assert said(got.out) == answer and home.notes == [] and "reason" not in got.record
    got = speak(home, [ev("run_completed", answer)], asked)           # no tool at all: the real timers are read
    assert said(got.out) == "You have no timers running." and home.notes[-1][0] == "timer_left"
