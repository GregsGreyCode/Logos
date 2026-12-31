"""Speaker tests (7 Dec, gateway/speaker_tests.py): each change behind a switch, both ways; the registry, the file,
the copies for the wake word service, speech-to-text and the agents, the records and the results."""
import asyncio
import json
import os
import time

import pytest

from gateway import speaker_tests as st


@pytest.fixture
def env(tmp_path, monkeypatch):
    """The switches in a file of their own; HOME and the wake state folder under tmp_path."""
    e = {"HOME": str(tmp_path), "LOGOS_SPEAKER_TESTS": str(tmp_path / "speaker-tests.json"),
         "XDG_STATE_HOME": str(tmp_path / "state")}
    for k, v in e.items():
        monkeypatch.setenv(k, v)
    return e


def flip(sid, value, env):
    st.save(sid, value, env)


# ── the registry ─────────────────────────────────────────────────────────────────────────────

def test_every_switch_has_a_group_a_label_a_tip_and_a_known_place():
    ids = [s.id for s in st.SWITCHES]
    assert len(ids) == len(set(ids))
    groups = {g for g, _ in st.GROUPS}
    for s in st.SWITCHES:
        assert s.group in groups and s.label and s.tip and s.kind in ("switch", "timed", "info", "ha"), s.id
        assert set(s.where) <= {"logos", "wake", "stt", "home_assistant"}, s.id
        assert len(s.label) <= 50, s.id
    assert st.IDS == {s.id for s in st.SWITCHES if s.kind in ("switch", "timed")}
    assert "listen_again" not in st.IDS and "wake_sound" not in st.IDS
    # Before these tests: every change on, end-of-turn off (it never ran on the real speaker), the recording off.
    assert not st.BY_ID["stt_end"].default and not st.BY_ID["tv_end"].default and not st.BY_ID["unclear_capture"].default
    assert all(s.default for s in st.SWITCHES if s.kind == "switch" and s.id not in ("stt_end", "tv_end"))


def test_a_switch_is_at_its_default_until_changed_and_a_flip_reads_at_once(env):
    assert st.on("turn_guess", env) is True and st.on("stt_end", env) is False and st.on("nope", env) is False
    flip("turn_guess", False, env)
    assert st.on("turn_guess", env) is False
    assert json.loads(open(env["LOGOS_SPEAKER_TESTS"]).read())["switches"] == {"turn_guess": False}
    assert oct(os.stat(env["LOGOS_SPEAKER_TESTS"]).st_mode & 0o777) == "0o600"
    flip("turn_guess", True, env)                               # back at its default: nothing kept for it
    assert st.on("turn_guess", env) is True and st.load(env)["switches"] == {}
    with pytest.raises(KeyError):
        st.save("listen_again", False, env)                     # the firmware's own: no switch


def test_an_unreadable_file_is_every_switch_at_its_default(env):
    open(env["LOGOS_SPEAKER_TESTS"], "w").write("{not json")
    assert st.on("turn_guess", env) is True and st.active(env) == sorted(
        s.id for s in st.SWITCHES if s.kind == "switch" and s.default)
    open(env["LOGOS_SPEAKER_TESTS"], "w").write(json.dumps({"switches": {"turn_guess": "no", "bogus": False}}))
    assert st.on("turn_guess", env) is True and st.load(env)["switches"] == {}


def test_the_timed_one_is_on_for_two_hours_then_off(env):
    now = 1_800_000_000.0
    st.save("unclear_capture", True, env, now=now)
    assert st.on("unclear_capture", env, now + 60) and st.until("unclear_capture", env, now) == now + st.CAPTURE_S
    assert not st.on("unclear_capture", env, now + st.CAPTURE_S + 1)
    st.save("unclear_capture", False, env, now=now)
    assert not st.on("unclear_capture", env, now)


# ── the other places ─────────────────────────────────────────────────────────────────────────

def test_the_wake_service_gets_its_own_and_the_clip_test_while_recording(env):
    from gateway import wake, wake_host
    folder = wake_host.state_dir(env)
    folder.mkdir(parents=True)
    flip("wake_at_once", False, env)
    assert json.loads((folder / st.WAKE_FILE).read_text()) == {"on": {"wake_at_once": False, "name_near_miss": True,
                                                                      "unclear_capture": False,
                                                                      "gap_free_start": True}}      # 8 Dec
    assert not (folder / st.CLIPS_FILE).exists()
    flip("unclear_capture", True, env)
    clips = json.loads((folder / st.CLIPS_FILE).read_text())
    assert clips["only"] == "turned_down" and clips["by"] == "speaker_tests" and wake.test_mode(str(folder / st.CLIPS_FILE))
    (folder / "clips").mkdir()
    (folder / "clips" / "a.wav").write_bytes(b"x")
    (folder / "clips" / "a.json").write_text("{}")
    assert st.wake_clip_count(env) == 1
    flip("unclear_capture", False, env)                          # off: the test ends and what it kept is deleted
    assert not (folder / st.CLIPS_FILE).exists() and st.wake_clip_count(env) == 0


def test_a_clip_test_started_by_hand_is_left_alone(env):
    from gateway import wake_host
    folder = wake_host.state_dir(env)
    (folder / "clips").mkdir(parents=True)
    (folder / st.CLIPS_FILE).write_text(json.dumps({"until": time.time() + 600}))
    (folder / "clips" / "b.wav").write_bytes(b"x")
    st.write_wake_copy(env)
    assert (folder / st.CLIPS_FILE).exists() and st.wake_clip_count(env) == 1
    assert st.stop_wake_clips(env, force=True) == 1 and (folder / st.CLIPS_FILE).exists()


def test_the_wake_service_reads_its_switches_again_within_seconds(tmp_path):
    from gateway import wake
    state = str(tmp_path)
    assert wake.switch_on(state, "wake_at_once", now=0.0) is True                 # no file: the default
    (tmp_path / wake.TESTS_FILE).write_text(json.dumps({"on": {"wake_at_once": False}}))
    assert wake.switch_on(state, "wake_at_once", now=1.0) is True                 # read again after TESTS_S
    assert wake.switch_on(state, "wake_at_once", now=1.0 + wake.TESTS_S) is False
    assert wake.switch_on(state, "name_near_miss", now=1.0 + wake.TESTS_S) is True


def test_speech_to_text_and_the_agents_get_theirs(env):
    flip("stt_trim", False, env)
    got = st.for_stt(env)
    assert got == {"stt_trim": False, "stt_end": False, "tv_end": False, "gap_free_start": True, "capture_until": 0.0,
                   "record_until": 0.0,                                                              # 31 Dec
                   "tv_firm_trim": True, "tv_opening_voice": True, "tv_front_command": True}       # 16 Dec
    flip("time_and_date", False, env)
    assert st.for_agents(env) == {"turn_time_now": False, "failed_tool_no_claim": True, "voice_note_context": True}
    flip("voice_note_context", False, env)
    assert st.for_agents(env)["voice_note_context"] is False


def test_send_words_carries_the_switches(env, monkeypatch):
    from gateway import stt_host
    sent = {}

    class R:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return b'{"words": 2}'

    def urlopen(req, timeout=0):
        sent.update(json.loads(req.data))
        return R()
    import urllib.request
    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    flip("stt_end", True, env)
    assert stt_host.send_words([{"word": "Zoé"}], env, names=["Sam"]) == 2
    assert sent["tests"]["stt_end"] is True and sent["words"] == [{"word": "Zoé"}]


# ── speech to text ───────────────────────────────────────────────────────────────────────────

def test_trim_and_end_follow_the_switch_unless_the_speaker_file_sets_them():
    from gateway import stt
    ears = stt.Ears("", "", "")
    assert ears.trimming() is True and ears.ending() is False
    ears.set_tests({"stt_trim": False, "stt_end": True, "capture_until": 0})
    assert ears.trimming() is False and ears.ending() is True
    fixed = stt.Ears("", "", "", trim=True, end=False)               # STT_TRIM=1, STT_END=0 in the speaker file
    fixed.set_tests({"stt_trim": False, "stt_end": True})
    assert fixed.trimming() is True and fixed.ending() is False


def test_unclear_speech_is_kept_only_while_the_recording_is_on(tmp_path, monkeypatch):
    from gateway import stt
    folder = str(tmp_path / "clips")
    monkeypatch.setattr(stt, "CLIPS_DIR", folder)
    monkeypatch.setattr(stt.keep_clip, "__defaults__", (folder,))
    monkeypatch.setattr(stt.clip_count, "__defaults__", (folder,))
    monkeypatch.setattr(stt.drop_clips, "__defaults__", (folder,))
    for i in range(stt.CLIPS_MAX + 2):
        assert stt.keep_clip(b"\0\0" * 160, (16000, 2, 1), {"speech": 1.2, "seconds": 2.0, "why": ""})
        time.sleep(0.002)
    assert stt.clip_count() == stt.CLIPS_MAX
    row = json.loads(open(os.path.join(folder, sorted(os.listdir(folder))[0])).read()) \
        if sorted(os.listdir(folder))[0].endswith(".json") else None
    assert row is None or set(row) <= {"speech", "seconds", "why"}
    ears = stt.Ears("", "", "")
    ears.set_tests({"capture_until": time.time() + 60})
    assert ears.capturing() and stt.clip_count() == stt.CLIPS_MAX
    ears.set_tests({"capture_until": 0})                             # off or the time is up: deleted
    assert not ears.capturing() and stt.clip_count() == 0


# ── the record and the results ───────────────────────────────────────────────────────────────

def test_every_speaker_record_keeps_the_switches_that_were_on(env):
    from gateway import request_record as rr
    flip("turn_guess", False, env)
    row = rr.speaker_record(agent="household", device="pe1", at=1.0, seconds=1.0, end="logos", handler="timer")
    assert "turn_guess" not in row["tests"] and "wake_at_once" in row["tests"]
    kept = rr.clean({**row, "tests": ["wake_at_once", "made_up", 3, "listen_again"]})
    assert kept["tests"] == ["wake_at_once"]                        # registry ids only, never anything else


def test_no_words_after_a_certain_wake_is_a_record_now():
    from gateway import request_record as rr
    row = rr.clean(rr.speaker_record(agent="household", device="pe1", at=1.0, seconds=0.2, end=rr.UNCLEAR))
    assert (row["outcome"], row["reason"], row["path"][0]["outcome"]) == ("unclear", "unclear", "no_words")
    assert "no words" in rr.detail(row, "Home")
    row = rr.clean(rr.speaker_record(agent="household", device="pe1", at=1.0, seconds=0.2, end=rr.NOTHING_SAID, said=False))
    assert (row["outcome"], row["reason"]) == ("not_for_me", "nothing_said")
    row = rr.clean(rr.speaker_record(agent="household", device="pe1", at=1.0, seconds=0.2, end=rr.FILLER, said=False))
    assert (row["outcome"], row["reason"]) == ("not_for_me", "filler")


def rec(at, outcome="done", device="pe1", tests=("turn_guess",), wake="name"):
    return {"where": "speaker", "at": at, "device": device, "outcome": outcome, "tests": list(tests),
            "path": [{"stage": "heard", "outcome": "ok"}, {"stage": "wake", "outcome": wake}]}


def test_worked_first_time_is_done_or_answered_and_not_asked_again_within_30_seconds():
    rows = [rec(100), rec(110),                                     # asked again 10 s later: the first did not work
            rec(200, "unclear"), rec(205),                          # "didn't catch that", then said again: 1 of 2
            rec(300), rec(310, device="pe2"),                       # another speaker: not a retry
            rec(400, "asked"), rec(405, wake="follow_up"),          # the answer to its question: not a retry
            rec(500), rec(531),                                     # 31 s later: a new request
            rec(600, "not_answered"), rec(700, "not_for_me")]       # a failure; and one not counted at all
    judged = [ok for _, ok in st.first_time(rows)]
    assert judged == [False, True, False, True, True, True, True, True, True, True, False]


def test_results_count_each_switch_on_and_off_over_the_last_7_days():
    now = 1_800_000_000.0
    rows = [rec(now - 100, tests=("turn_guess",)), rec(now - 50, "unclear", tests=()), rec(now - 8 * 86400),
            {"where": "speaker", "at": now - 10, "device": "pe1", "outcome": "done", "path": []},   # before the tests
            {"where": "chat", "at": now - 5, "outcome": "done", "tests": []}]
    got = st.results(rows, now)
    assert got["requests"] == 2 and got["first"] == 1
    assert got["switches"]["turn_guess"] == {"on": {"n": 1, "first": 1}, "off": {"n": 1, "first": 0}}
    assert set(got["switches"]) == set(st.IDS)


def test_gap_free_start_counts_the_requests_whose_start_was_filled_in():
    """8 Dec: of the requests made with it on, how many had the start of the command won back from the wake's audio,
    and by how much on average (the heard stage's ``filled``)."""
    now = 1_800_000_000.0

    def with_fill(at, filled, tests=("gap_free_start",)):
        r = rec(at, tests=tests)
        if filled is not None:
            r["path"][0]["filled"] = filled
        return r
    rows = [with_fill(now - 400, 0.4), with_fill(now - 300, 0.6), with_fill(now - 200, 0.0),
            with_fill(now - 100, None), with_fill(now - 50, 0.9, tests=())]          # off: not counted as filled
    got = st.results(rows, now)["switches"]["gap_free_start"]
    assert got["on"]["n"] == 4 and got["off"]["n"] == 1 and got["filled"] == {"n": 2, "s": 0.5}
    assert st.BY_ID["gap_free_start"].group == "hearing" and set(st.BY_ID["gap_free_start"].where) == {"wake", "stt"}


# ── each switch, both ways ───────────────────────────────────────────────────────────────────

def test_name_near_miss(env):
    from gateway import wake
    for heard in ("Alex", "Alex.", "Elexa", "Lexa", "Alexia", "a lexer"):
        assert wake.heard_name(heard, "Alexa", near=True) and not wake.heard_name(heard, "Alexa", near=False), heard
    for heard in ("Alexis", "Alex said the thing", "Alexander", "Elixir", "Alec", "lexus"):
        assert not wake.heard_name(heard, "Alexa", near=True), heard
    assert wake.heard_name("Alexa", "Alexa", near=False)
    assert not wake.near_bare("Fin", "Juno")                         # a short name is never taken from a near miss


def test_turn_guess(env):
    from gateway import fast_home as fh
    assert fh.heard_as_turn("sun on the balcony") == "turn on the balcony"
    assert fh.heard_as_turn("tunnel balcony") == "turn on balcony"
    flip("turn_guess", False, env)
    assert fh.heard_as_turn("sun on the balcony") == "sun on the balcony"
    assert fh.heard_as_turn("tunnel balcony") == "tunnel balcony"


def test_polite_commands(env):
    from gateway import fast_home as fh
    said = {"Would you mind turning off the balcony for me?": "turn off the balcony",
            "Could you please turn on the kitchen light": "turn on the kitchen light",
            "Can you please switch off the lounge, if you can": "switch off the lounge",
            "Would you mind turning the balcony light off, please?": "turn the balcony light off"}
    for text, want in said.items():
        assert fh.normalise(text) == want, text
    assert fh.normalise("mind the step") == "mind the step"
    flip("polite_commands", False, env)
    assert fh.normalise("Would you mind turning off the balcony for me?") == "mind turning off the balcony"


def test_timer_garbled_start(env):
    from gateway import timers as tm
    got = tm.parse("It's not a one minute timer")                     # what was heard for "Start a one minute timer"
    assert got is not None and got.action == "set" and got.seconds == 60
    assert tm.parse("Start a one minute timer").seconds == 60       # and the real words (fixed the same day)
    for text in ("Is there a one minute timer", "Don't start a one minute timer", "What a one minute timer",
                 "How long a one minute timer", "Not a one minute timer", "There's a 5 minute timer",
                 "He's got a five minute timer", "Its not a pasta timer"):
        assert tm.parse(text) is None, text
    flip("timer_garbled_start", False, env)
    assert tm.parse("It's not a one minute timer") is None
    assert tm.parse("Start a one minute timer").seconds == 60


def test_time_and_date(env):
    from gateway import speaker_basics as sb
    for text, kind in (("Time?", "time"), ("time.", "time"), ("Date?", "date"), ("What day?", "date"),
                       ("Today's date?", "date"), ("What time is it?", "time"), ("Quelle heure est-il ?", "time")):
        got = sb.match(text)
        assert got is not None and got.kind == kind, text
        assert sb.clock_ask(text).kind == kind
    assert sb.match("Time to go") is None and sb.match("timer") is None
    flip("time_and_date", False, env)
    assert sb.match("Time?") is None and sb.clock_ask("What time is it?") is None
    assert sb.match("What time is it?").kind == "time"              # as before: the speaker answered that already


def test_clipped_names(env):
    from gateway import fast_home as fh
    idx = {"lights": [{"id": "light.balcony", "name": "Balcony light", "room": "Balcony"},
                      {"id": "light.kitchen", "name": "Kitchen", "room": "Kitchen"},
                      {"id": "light.ballroom", "name": "Ballroom", "room": "Ballroom"},
                      {"id": "light.read", "name": "Read", "room": "Lounge"},
                      {"id": "light.bench", "name": "Bench", "room": "Garden"}],
           "rooms": [{"id": "balcony", "name": "Balcony", "lights": ["light.balcony"]},
                     {"id": "kitchen", "name": "Kitchen", "lights": ["light.kitchen"]}]}
    cat = fh.Catalogue.build(idx)
    names = lambda t: [x.name for x in (fh.match(t, cat).targets if fh.match(t, cat) else [])]   # noqa: E731
    assert names("Turn off Balk.") == ["Balcony"]                    # 20:14 on 7 Dec: "Balk" went to the agent
    assert names("turn on kitch") == ["Kitchen"] and names("turn on reads") == ["Read"]
    assert names("turn off ball") == ["Ballroom"] and names("turn off bal") == []    # 3 letters: never a guess
    two = fh.Catalogue.build({"lights": [{"id": "light.kitchen", "name": "Kitchen"}, {"id": "light.kitchenette", "name": "Kitchenette"}]})
    assert fh.match("turn on kitch", two) is None                    # two names start the same way: never a guess
    for short in ("turn off be", "turn off the", "turn off ben", "turn off sovo"):
        assert names(short) == [], short
    flip("clipped_names", False, env)
    assert names("Turn off Balk.") == [] and names("turn on reads") == ["Read"]   # "reads" sounds like Read (names_by_sound)
    flip("names_by_sound", False, env)
    assert names("turn on reads") == []
    assert names("turn off balcony") == ["Balcony"]


def test_fillers_silent_unit():
    from gateway import voice_converse as vc
    for t in ("So.", "Um…", "Okay.", "Right.", "Yeah", "Hmm"):
        assert vc.filler_only(t), t
    for t in ("So turn on the light", "Yes please", "Stop", "Thanks"):
        assert not vc.filler_only(t), t


def test_details_in_chat_and_unclear_sorry_lines_have_french():
    from gateway import voice_converse as vc
    assert vc.FRENCH[vc.DID_NOT_CATCH] and vc.FRENCH[vc.ONLY_IN_CHAT]


def test_denied_ask_again(env):
    from gateway import claim_guard as cg
    seen = cg.Seen()
    seen.asked, seen.complete = "Would you mind turning off the balcony for me?", True
    said = "There are no devices set up on the balcony."
    assert cg.retry_for(said, seen, ["light", "switch", "scene"]) == cg.DENIED
    assert cg.looks_refusal(said, seen)
    flip("denied_ask_again", False, env)
    assert cg.retry_for(said, seen, ["light", "switch", "scene"]) == ""
    assert not cg.looks_refusal(said, seen)


def test_denied_after_other_tools(env):
    """20:14 on 7 Dec: "Turn off Balk." → routine_options, change_routine ×3 (all done:false), then this."""
    from gateway import claim_guard as cg
    said = "I don't have the ability to directly turn off devices by name like 'Balk'. Which light did you mean?"
    assert cg.denies(said) and cg.denies("I can't control devices by name.")

    def turn():
        seen = cg.Seen()
        seen.asked, seen.complete = "Turn off Balk.", True
        seen.see("mcp_logos_routine_options"); seen.result("mcp_logos_routine_options", '{"done": true}')
        for _ in range(3):
            seen.see("mcp_logos_change_routine"); seen.result("mcp_logos_change_routine", '{"done": false}')
        return seen
    assert cg.retry_for(said, turn(), ["light", "switch", "scene"]) == cg.DENIED_TOOLS
    assert cg.looks_refusal(said, turn())
    looked = turn()
    looked.see("mcp_house_list_lights")                              # it looked at the lights: its answer stands
    assert cg.retry_for(said, looked, ["light", "switch", "scene"]) == ""
    changed = turn()
    changed.see("mcp_logos_create_routine")                          # something was done: never twice
    assert cg.retry_for(said, changed, ["light", "switch", "scene"]) == ""
    flip("denied_after_other_tools", False, env)
    assert cg.retry_for(said, turn(), ["light", "switch", "scene"]) == "" and not cg.looks_refusal(said, turn())


def test_denied_after_other_tools_has_its_own_reason():
    from gateway import failure_digest as fd, request_record as rr
    row = rr.clean(rr.speaker_record(agent="household", device="pe1", at=1.0, seconds=3.0, end="ok", handed=True,
                                     reason=rr.DENIED_TOOLS, model="qwen"))
    assert row["reason"] == "denied_no_family_tool" and "asked again" in rr.REASON_WORDS[row["reason"]]
    assert [k for k, *_ in fd.from_records([{**row, "id": "r1"}])] == ["speaker.denied_no_tool"]


def test_question_read_backed(env):
    from gateway import claim_guard as cg
    seen = cg.Seen()
    seen.asked, seen.complete = "Is the balcony light on?", True
    seen.see("mcp_house_list_lights")
    assert seen.backed("light")
    flip("question_read_backed", False, env)
    assert not seen.backed("light")


def test_failed_tool_no_claim(env):
    """cancel_timer said there was no such timer, and the agent said "I have canceled the last running timer"."""
    from gateway import claim_guard as cg
    said = "I have canceled the last running timer."
    preview = '{\\"done\\": false, \\"tell\\": \\"There is no such timer. list_timers shows them.\\"}'
    assert cg.claims(said) == ["timer_stop"]

    def turn(result):
        seen = cg.Seen()
        seen.asked, seen.complete = "cancel the last timer", True
        seen.see("mcp_logos_cancel_timer"); seen.result("mcp_logos_cancel_timer", result)
        return seen
    assert cg.unbacked(said, turn(preview)) == "timer_stop"
    assert cg.unbacked(said, turn('{"done": true, "tell": "Cancelled."}')) == ""
    assert cg.retry_for(said, turn(preview)) == ""                   # Logos reads the real timers instead
    flip("failed_tool_no_claim", False, env)
    assert cg.claims(said) == [] and not cg.failed_result(preview)


def test_failed_tool_no_claim_in_the_chat_plugin(tmp_path, monkeypatch):
    import importlib.util
    from pathlib import Path
    plugin = Path(__file__).resolve().parents[2] / "infra" / "agent-plugins" / "logos-fast-home" / "__init__.py"
    spec = importlib.util.spec_from_file_location("logos_fast_home_tests", plugin)
    fh = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fh)
    monkeypatch.setattr(fh, "HOME", str(tmp_path))
    assert fh._not_done('{\\"done\\": false}') and fh._not_done("There is no such timer.")
    (tmp_path / "logos-tests.json").write_text('{"failed_tool_no_claim": false}')
    assert not fh._not_done("There is no such timer.") and fh._not_done('{"done": false}')


def test_a_cancel_said_and_not_done_reads_the_real_timers():
    from gateway import timers_api

    class Store:
        def find(self, hid, label, who):
            return []
    svc = type("S", (), {"store": Store(), "clock": staticmethod(time.time)})()
    app = {"timers": svc}
    words, how = asyncio.run(timers_api.instead(app, "household", {"tools": ["timers"]}, "cancel the timer",
                                                "timer_stop", "I have canceled the timer."))
    assert how in ("read", "honest") and "cancel" in words.lower() and "set" not in words.lower()


def test_name_stops_ring(heard_env):
    from gateway import wake_host
    env, write = heard_env
    write({"agent": "household", "phrase": "Alexa", "id": "alexa", "how": "spotter", "at": 100.0})
    assert wake_host.stop_heard(50.0, env) is False                   # not the stop word
    assert wake_host.stop_heard(50.0, env, any_name=True) is True     # the switch on: an agent's name counts
    assert wake_host.stop_heard(50.0, env, any_name=True) is False    # once


@pytest.fixture
def heard_env(tmp_path):
    from gateway import wake_host
    wake_host.forget()
    e = {"HOME": str(tmp_path)}
    folder = wake_host.state_dir(e)
    folder.mkdir(parents=True)

    def write(*rows):
        (folder / "heard.json").write_text(json.dumps({"heard": list(rows)}))
    yield e, write
    wake_host.forget()


def test_routines_asked_only(env):
    from gateway import routines_api, timers_api
    timers_api.speaking("household", "pe1", words="Turn off Balk.")
    try:
        got = routines_api.spoken_refusal("household")
        assert got and got["done"] is False and got["tell"].startswith("Not done:")
        timers_api.speaking("household", "pe1", words="When I say movie time, dim the lounge")
        assert routines_api.spoken_refusal("household") is None
        timers_api.speaking("household", "pe1", words="Turn off Balk.")
        flip("routines_asked_only", False, env)
        assert routines_api.spoken_refusal("household") is None
    finally:
        timers_api.speaking("household", "pe1", on=False)
    flip("routines_asked_only", True, env)
    assert routines_api.spoken_refusal("household") is None         # not at the speaker: a chat may ask for one
    for words in ("make a routine for bedtime", "every morning at 7 open the blinds", "chaque matin allume la cuisine"):
        assert routines_api.asks_routine(words), words
    assert not routines_api.asks_routine("Turn off Balk.")


def test_timers_asked_only(env):
    from gateway import timers_api
    timers_api.speaking("household", "pe1", words="Turn on kitchen to a hundred percent.")
    try:
        got = timers_api.spoken_timer_refusal("household", "set")
        assert got and got["done"] is False and "set_lights" in got["tell"]
        assert timers_api.spoken_timer_refusal("household", "list") is None
        for words in ("Got a five minute timer?", "Remind me in ten", "Start a timer for the pasta", "Mets un minuteur"):
            timers_api.speaking("household", "pe1", words=words)
            assert timers_api.spoken_timer_refusal("household", "set") is None, words
        timers_api.speaking("household", "pe1", words="Turn on kitchen to a hundred percent.")
        flip("timers_asked_only", False, env)
        assert timers_api.spoken_timer_refusal("household", "set") is None
    finally:
        timers_api.speaking("household", "pe1", on=False)
    flip("timers_asked_only", True, env)
    assert timers_api.spoken_timer_refusal("household", "set") is None          # a chat may set one freely


def test_full_brightness_claim_needs_a_lights_call():
    from gateway import claim_guard
    assert claim_guard.claims("Kitchen lights are now at full brightness.", "Turn on kitchen to a hundred percent.") == ["light"]
    assert claim_guard.claims("Are the kitchen lights at full brightness?") == []


def test_wake_sound_is_home_assistants_own_switch(env, monkeypatch):
    from gateway import speaker_basics, timers_api
    monkeypatch.setattr(timers_api, "speaker_conf", lambda e: {"entity": "assist_satellite.home_assistant_voice_0a1b2c_assist_satellite"})
    assert st.wake_sound_entity(env) == "switch.home_assistant_voice_0a1b2c_wake_sound"
    calls, state = [], {"state": "on"}

    def call(ha, method, path, data=None):
        calls.append((method, path, data))
        if method == "POST":
            state["state"] = "off" if path.endswith("turn_off") else "on"
            return []
        return dict(state)
    monkeypatch.setattr(speaker_basics, "_call", call)
    monkeypatch.setattr(speaker_basics, "_ha", lambda e: {"url": "http://ha.invalid", "token": "t"})
    assert st.wake_sound(env) is True
    assert st.set_wake_sound(False, env) is False
    assert ("POST", "/api/services/switch/turn_off", {"entity_id": "switch.home_assistant_voice_0a1b2c_wake_sound"}) in calls
    monkeypatch.setattr(timers_api, "speaker_conf", lambda e: {"entity": ""})
    assert st.wake_sound_entity(env) == "" and st.wake_sound(env) is None
    with pytest.raises(KeyError):
        st.set_wake_sound(True, env)


def test_the_page_has_every_switch_with_its_state_and_the_results(env, monkeypatch):
    monkeypatch.setattr(st, "wake_sound_entity", lambda e=None: "")
    monkeypatch.setattr(st, "_clips", lambda e=None: 4)
    flip("fillers_silent", False, env)
    got = st.page([rec(time.time() - 10, tests=("turn_guess",))], env)
    by = {r["id"]: r for r in got["switches"]}
    assert by["fillers_silent"]["on"] is False and by["turn_guess"]["on"] is True and "on" not in by["listen_again"]
    assert by["wake_sound"]["known"] is False and by["unclear_capture"]["until"] == 0.0
    assert got["clips"] == 4 and got["results"]["requests"] == 1
    assert [g["id"] for g in got["groups"]] == ["waking", "hearing", "understanding", "answering"]


# ── at the speaker (gateway/voice_converse.py) ───────────────────────────────────────────────

def _speak(tmp_path, monkeypatch, timers, text, how="spotter", wake_id="alexa", links=None):
    """One request after a wake (``how``: spotter, recheck, unconfirmed…); (the reply, the records kept)."""
    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer
    from gateway import request_record as rr, voice_converse as vc, wake_host
    from tests.unit.test_fast_home import FakeLinks, fast
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.delenv("LOGOS_VOICE_AGENT", raising=False)
    det = {"id": wake_id, "agent": "household", "how": how, "at": time.time(), "wake": "w1"}
    monkeypatch.setattr(wake_host, "agent_for", lambda conversation_id="", env=None, now=None: "household")
    monkeypatch.setattr(wake_host, "last_detection", lambda since: dict(det))
    monkeypatch.setattr(wake_host, "woken_since", lambda since: True)
    monkeypatch.setattr(wake_host, "phrases_of", lambda agent, definition=None, *a, **k: [{"phrase": "Alexa", "id": "alexa"}])
    vc._chains.clear(); vc._asked_last.clear()
    f, _ = fast(tmp_path)
    records = rr.Records(None)
    links = links or FakeLinks(down=True)

    def make():
        a = web.Application()
        a["agent_links"] = links
        a["fast_home"] = f
        if timers is not None:
            a["timers"] = timers
        vc.register(a)
        a[rr.KEY] = records
        return a

    async def run():
        async with TestClient(TestServer(make())) as c:
            r = await c.post(vc.PATH, json={"text": text, "device_id": "pe1"}, headers={"Authorization": f"Bearer {vc.token()}"})
            return await r.json()
    return asyncio.run(run()), records.rows


def test_unclear_sorry(env, tmp_path, monkeypatch):
    from gateway import tts
    from gateway.stt import UNCLEAR, NOTHING_HEARD
    out, rows = _speak(tmp_path, monkeypatch, None, UNCLEAR)
    assert tts.unmark(out["speech"])[0] == "Sorry, I didn't catch that." and out["continue"] is True
    assert rows[-1]["outcome"] == "unclear" and "unclear_sorry" in rows[-1]["tests"]
    out, rows = _speak(tmp_path, monkeypatch, None, NOTHING_HEARD)             # no speech at all: silence, a record
    assert out["speech"] == "" and rows[-1]["reason"] == "nothing_said"
    out, rows = _speak(tmp_path, monkeypatch, None, UNCLEAR, how="unconfirmed")   # a maybe with no verdict: silent
    assert out["speech"] == "" and rows == []
    from gateway import wake_host

    async def confirmed(wake, *a, **k):
        return True
    monkeypatch.setattr(wake_host, "wait_verdict", confirmed)       # a maybe the second check then said was the name
    out, rows = _speak(tmp_path, monkeypatch, None, UNCLEAR, how="unconfirmed")
    assert tts.unmark(out["speech"])[0] == "Sorry, I didn't catch that."

    async def turned_down(wake, *a, **k):
        return False
    monkeypatch.setattr(wake_host, "wait_verdict", turned_down)     # a false wake: silent, no record
    out, rows = _speak(tmp_path, monkeypatch, None, UNCLEAR, how="unconfirmed")
    assert out["speech"] == "" and rows == []
    flip("unclear_sorry", False, env)
    out, rows = _speak(tmp_path, monkeypatch, None, UNCLEAR)
    assert out["speech"] == "" and rows[-1]["outcome"] == "unclear" and "unclear_sorry" not in rows[-1]["tests"]


def test_fillers_silent(env, tmp_path, monkeypatch):
    out, rows = _speak(tmp_path, monkeypatch, None, "Alexa, um.")
    assert out["speech"] == "" and out["continue"] is False and rows[-1]["reason"] == "filler"
    flip("fillers_silent", False, env)
    out, rows = _speak(tmp_path, monkeypatch, None, "Alexa, um.")
    assert out["speech"] != "" and rows[-1].get("reason") != "filler"          # on to the agent (here: down)


def test_a_filler_after_a_question_is_an_answer(env, tmp_path, monkeypatch):
    from gateway import voice_converse as vc
    real_clear = vc._asked_last.clear
    monkeypatch.setattr(vc, "_asked_last", AskedLast({"pe1": time.monotonic()}))   # the last answer here asked
    out, rows = _speak(tmp_path, monkeypatch, None, "Alexa, okay.")
    assert rows[-1].get("reason") != "filler"
    del real_clear


class AskedLast(dict):
    def clear(self):                                                  # _speak clears it: kept for this test
        pass


def test_name_stops_ring_at_the_speaker(env, tmp_path, monkeypatch):
    from gateway import tts
    from gateway.stt import NOTHING_HEARD
    from tests.unit.test_timers import svc
    t, clock = svc(tmp_path)
    t.handle("set a timer for 1 minute", context="x", household="household")
    clock.t += 60
    t.store.tick()
    assert t.store.ringing(None)
    out, _ = _speak(tmp_path, monkeypatch, t, NOTHING_HEARD)          # "Alexa" over the ringing, then nothing
    assert tts.unmark(out["speech"])[0] == "Timer stopped." and t.store.ringing(None) == []
    t2, clock2 = svc(tmp_path / "two")
    t2.handle("set a timer for 1 minute", context="x", household="household")
    clock2.t += 60
    t2.store.tick()
    flip("name_stops_ring", False, env)
    out, _ = _speak(tmp_path, monkeypatch, t2, NOTHING_HEARD)
    assert out["speech"] == "" and t2.store.ringing(None)


def test_details_in_chat(env, tmp_path, monkeypatch):
    from gateway import tts, voice_converse as vc
    from tests.unit.test_voice_converse import FakeClient, FakeLinks as VCLinks, ev
    answer = [ev("run_completed", "Details: Your dentist is on Thursday at 10:30.")]
    out, _ = _speak(tmp_path, monkeypatch, None, "Alexa, when is my dentist", links=VCLinks(FakeClient(list(answer))))
    assert tts.unmark(out["speech"])[0] == vc.ONLY_IN_CHAT
    flip("details_in_chat", False, env)
    out, _ = _speak(tmp_path, monkeypatch, None, "Alexa, when is my dentist", links=VCLinks(FakeClient(list(answer))))
    assert tts.unmark(out["speech"])[0] == vc.FAILED


def test_stop_the_timer_after_the_name_stopped_the_ring_says_it_stopped(env, tmp_path, monkeypatch):
    """9 Dec: "Alexa, stop the timer" over a ringing one. The name stops the ringing first (the ringing loop), so
    the words find nothing ringing: the answer is still "Timer stopped.", never "there is no timer"."""
    from gateway import tts, timers as tm
    from tests.unit.test_timers import svc
    for words in ("Alexa, stop the timer", "Alexa, cancel the timer", "Alexa stop"):
        t, clock = svc(tmp_path / words.replace(" ", "_").replace(",", ""))
        t.handle("set a timer for 1 minute", context="x", household="household")
        clock.t += 60
        t.store.tick()
        hit = t.stop_ringing("wake word")                             # as the ringing loop does on hearing the name
        t.word_stop, t.word_stop_how = (t.clock(), tm.said_change("stop", hit, t.clock(), hit[0].lang)), "wake word"
        assert t.store.ringing(None) == []
        out, _ = _speak(tmp_path, monkeypatch, t, words)
        assert tts.unmark(out["speech"])[0] == "Timer stopped.", (words, out["speech"])


def test_an_answer_to_its_question_with_no_words_is_asked_for_once_more(env, tmp_path, monkeypatch):
    """10 Dec: "Whose Spotify: Alex's or Robin's?", then "Alex's" came as speech with no words, twice: the question
    was dropped without a word. Now: sorry, the mic opens once more, and the question is still open."""
    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer
    from gateway import request_record as rr, speaker_music, tts, voice_converse as vc, wake_host
    from gateway.stt import UNCLEAR
    from tests.unit.test_fast_home import FakeLinks, fast
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.delenv("LOGOS_VOICE_AGENT", raising=False)
    monkeypatch.setattr(wake_host, "agent_for", lambda conversation_id="", env=None, now=None: "household")
    monkeypatch.setattr(wake_host, "last_detection", lambda since: None)          # a follow-up: no wake word
    monkeypatch.setattr(wake_host, "woken_since", lambda since: False)
    vc._chains.clear(); vc._asked_last.clear(); vc._sorry_for.clear()
    f, _ = fast(tmp_path)

    def make():
        a = web.Application()
        a["agent_links"] = FakeLinks(down=True)
        a["fast_home"] = f
        vc.register(a)
        a[rr.KEY] = rr.Records(None)
        return a

    async def run():
        async with TestClient(TestServer(make())) as c:
            r = await c.post(vc.PATH, json={"text": UNCLEAR, "device_id": "pe1"}, headers={"Authorization": f"Bearer {vc.token()}"})
            return await r.json()
    assert asyncio.run(run()) == {"speech": "", "conversation_id": "", "agent": "", "continue": False}   # nothing was asked
    asked = time.monotonic()
    vc._asked_last["pe1"] = asked
    speaker_music._pending["pe1"] = (asked - 25, "the request", [])
    out = asyncio.run(run())
    assert tts.unmark(out["speech"])[0] == "Sorry, I didn't catch that." and out["continue"] is True
    assert speaker_music._pending["pe1"][0] > asked - 1 and speaker_music._pending["pe1"][1] == "the request"
    out = asyncio.run(run())                                                     # once per question
    assert out["speech"] == "" and out["continue"] is False
    vc._asked_last["pe1"] = time.monotonic() - 60                                # asked long ago: not an answer
    assert asyncio.run(run())["continue"] is False
    speaker_music._pending.clear()
