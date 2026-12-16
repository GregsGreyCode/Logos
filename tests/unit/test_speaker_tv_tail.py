"""With the speaker's TV on, speech that follows a request (16 Dec): gateway/speaker_front.py, voice_converse.py (a command
at the front of the sentence, the agent told the TV is on), gateway/stt.py (the firmer trim, the voice that said the
name, the bounds the front command uses) and gateway/speaker_tv.py (telling the speech-to-text container).

Nothing here calls a real Home Assistant, TV or speaker: the TV's state is a fake ``GET``."""
import asyncio
import json

import pytest

from gateway import request_record as rr, speaker_front as sf, speaker_tests as st, speaker_tv, stt, voice_converse as vc
from gateway import voiceprint as vp
from tests.unit.test_speaker_gate import FakeHA, conf, tv
from tests.unit.test_speaker_tests import _speak, env, flip      # noqa: F401  (fixture)
from tests.unit.test_stt import DeafEars, kept_s, pcm_of, room, sound, take
from tests.unit.test_timers import svc


@pytest.fixture(autouse=True)
def _fresh():
    speaker_tv.forget()
    yield
    speaker_tv.forget()


# ── which stretches may be offered (gateway/speaker_front.py) ─────────────────────────────────

def w(text):
    return text.split()


def row(n, *bounds, tv_on=True):
    """What the speech-to-text service says: the words in all, and each boundary (words before, dB under)."""
    return {"tv": tv_on, "front": {"n": n, "bounds": [{"words": a, "gap": 0.6, "drop": d} for a, d in bounds]}}


def ends(words, lead, r):
    return [s.end for s in sf.plan(w(words), lead, r)]


def test_a_boundary_in_the_sound_and_a_rest_that_is_not_a_continuation_may_be_tried():
    t = "Alexa, balcony lights on. He said he would never go back to that place"
    assert ends(t, 1, row(len(w(t)), (4, 12.0))) == [4]
    t = "Alexa, set a timer for 5 minutes and then he said he would never go back"
    assert ends(t, 1, row(len(w(t)), (7, 12.0))) == [7]                 # "and then he said …": a long, much quieter rest


def test_a_rest_that_continues_the_sentence_needs_much_more_evidence():
    t = "Alexa, turn the lights on in the kitchen"                       # a real request: 3 words follow
    assert ends(t, 1, row(len(w(t)), (5, 12.0))) == []
    t = "Alexa, set a timer for five minutes and tell me when the pasta is done"
    assert ends(t, 1, row(len(w(t)), (7, 7.0))) == []                    # a quieter rest, not clearly: and + 7 words
    assert ends(t, 1, row(len(w(t)), (7, 11.0))) == [7]                  # clearly quieter and long: the TV
    t = "Alexa, what time is it in Tokyo"
    assert ends(t, 1, row(len(w(t)), (5, 15.0))) == []                   # only 2 words follow


def test_no_boundary_in_the_sound_or_a_rest_not_quieter_is_nothing_to_try():
    t = "Alexa, turn the lights on when I get home tonight please"
    assert ends(t, 1, {"tv": True}) == []                                # the sound looked: no boundary
    assert ends(t, 1, row(len(w(t)), (5, 2.0))) == []                    # a rest as loud as the request: the person going on
    assert ends(t, 1, row(99, (5, 15.0))) == []                          # not these words
    assert ends(t, 1, row(len(w(t)), (5, 15.0), tv_on=False)) == ends(t, 1, None) == []   # no TV in the sound: words only


def test_a_stretch_never_ends_on_a_word_a_command_cannot_end_on():
    for t, at in (("Alexa, turn on the light and then the kids were asleep upstairs", 6),    # ends on "and"
                  ("Alexa, set a timer for five then the film is about to start", 6),        # ends on a number
                  ("Alexa, remind me to call the dentist tomorrow morning at nine", 4)):     # ends on "to"
        assert ends(t, 1, row(len(w(t)), (at, 20.0))) == [], t


def test_what_cancels_removes_or_locks_is_never_taken_from_the_front():
    for t in ("Alexa, cancel the timer. He said he would never go back to that place",
              "Alexa, remove milk from the list. He said he would never go back",
              "Alexa, annule le minuteur. Il a dit qu'il ne reviendrait jamais ici",
              "Alexa, supprime le lait de la liste. Il a dit qu'il ne reviendrait jamais"):
        words = w(t)
        for at in range(2, len(words) - 3):
            assert ends(t, 1, row(len(words), (at, 20.0))) == [], (t, at)
        assert [s.end for s in sf.plan(words, 1, None)] == [], t


def test_with_no_sound_evidence_only_a_sentence_of_its_own_with_a_long_rest_is_tried():
    t = "Alexa, balcony lights on. He said he would never go back to that place"
    assert ends(t, 1, None) == [4]
    assert ends(t, 1, {"embedding": [0.1]}) == [4]                        # a row with no TV in it: the same
    assert ends("Alexa, balcony lights on he said he would never go back to that place", 1, None) == []    # no full stop
    assert ends("Alexa, balcony lights on. Then he said he would never go back", 1, None) == []             # a continuation word
    assert ends("Alexa, balcony lights on. He said he would", 1, None) == []                                # too short a rest
    assert ends("Alexa, lights. He said he would never go back to that place", 1, None) == []                # one word only
    assert ends("Alexa, what time is it in Tokyo. I want to go there next year really", 1, None) == [7]     # a sentence, not a continuation


def test_french_the_same_rules():
    t = "Alexa, allume la lumière du balcon. Il a dit qu'il ne reviendrait jamais ici"
    assert ends(t, 1, None) == [6]
    assert ends(t.replace(". Il", " et il"), 1, None) == []
    t = "Alexa, mets un minuteur de cinq minutes et dis-moi quand les pâtes sont prêtes"
    assert ends(t, 1, row(len(w(t)), (8, 7.0))) == []                      # "et …": a continuation, not clearly quieter
    t = "Alexa, éteins la lumière dans la cuisine"
    assert ends(t, 1, row(len(w(t)), (5, 12.0))) == []                     # "dans la cuisine": only 3 words, and a continuation
    assert sf.plain("L'heure") == "l" and sf.plain("À") == "a" and sf.plain("éteins") == "eteins"
    t = "Alexa, quelle heure est-il à Tokyo"
    assert ends(t, 1, row(len(w(t)), (4, 15.0))) == []


def test_at_most_three_stretches_longest_first():
    t = "Alexa, one two three four five six seven eight nine ten eleven twelve thirteen fourteen"
    got = ends(t, 1, row(len(w(t)), (3, 12.0), (5, 12.0), (7, 12.0), (9, 12.0)))
    assert got == [9, 7, 5] or len(got) <= sf.MAX_TRIES and got == sorted(got, reverse=True)


# ── at the speaker ────────────────────────────────────────────────────────────────────────────

TV_TEXT = "Alexa, set a timer for 5 minutes. He said he would never go back to that place"


def speak(tmp_path, monkeypatch, text, *, tv_state="on", heard=None, timers=None):
    """One request: (the reply, the records, the timers)."""
    conf(tmp_path / ".config", "TTS_BIND=192.0.2.2\nANNOUNCE_ENTITY=assist_satellite.kitchen\n")
    FakeHA(monkeypatch, [tv(tv_state)] if tv_state else [])
    speaker_tv.forget()

    async def fake_row(_text):
        return heard
    monkeypatch.setattr(vc, "_heard_row", fake_row)
    t, _ = timers or svc(tmp_path / "timers")
    out, rows = _speak(tmp_path / ".config", monkeypatch, t, text)
    return out, rows, t


def test_the_command_at_the_front_is_done_and_the_tv_after_it_is_dropped(env, tmp_path, monkeypatch):
    n = len(w(TV_TEXT))
    out, rows, t = speak(tmp_path, monkeypatch, TV_TEXT, heard=row(n, (7, 14.0)))
    assert "5 minutes" in out["speech"] and out["continue"] is False
    last = rows[-1]
    assert last["handled_by"] == "logos" and last["outcome"] == "done"
    logos = next(s for s in last["path"] if s["stage"] == "logos")
    assert logos["front"] is True and logos["dropped"] == n - 7 and logos["handler"] == "timer"
    assert "tv_front_command" in last["tests"]
    assert TV_TEXT.split(".")[1].strip() not in json.dumps(last)             # no word of what was heard


def test_with_no_sound_the_sentence_of_its_own_is_enough_but_a_run_on_sentence_is_not(env, tmp_path, monkeypatch):
    out, rows, t = speak(tmp_path, monkeypatch, TV_TEXT, heard=None)
    assert "5 minutes" in out["speech"]
    assert next(s for s in rows[-1]["path"] if s["stage"] == "logos")["front"] is True
    out, rows, t = speak(tmp_path, monkeypatch, "Alexa, set a timer for 5 minutes he said he would never go back to that place",
                         heard=None)
    assert "5 minutes" not in out["speech"]


def test_a_longer_real_request_that_starts_like_a_command_is_never_cut(env, tmp_path, monkeypatch):
    text = "Alexa, set a timer for 5 minutes and tell me when the pasta is done"
    n = len(w(text))
    seen = []
    orig = vc._front_chain

    async def spy(*a, **k):
        seen.append(a[3])
        return await orig(*a, **k)
    monkeypatch.setattr(vc, "_front_chain", spy)
    out, rows, t = speak(tmp_path, monkeypatch, text, heard=row(n, (7, 8.0)))      # a boundary, a little quieter
    assert seen == []                                                              # never even offered
    assert "front" not in json.dumps(rows[-1]["path"]) or next(s for s in rows[-1]["path"] if s["stage"] == "logos").get("front") is False


def test_with_the_tv_off_or_unknown_nothing_changes_and_nothing_is_read_for_it(env, tmp_path, monkeypatch):
    n = len(w(TV_TEXT))
    for state in ("off", "standby", "unavailable"):
        out, rows, t = speak(tmp_path, monkeypatch, TV_TEXT, tv_state=state, heard=row(n, (7, 14.0)))
        logos = [s for s in rows[-1]["path"] if s["stage"] == "logos"]
        assert "5 minutes" not in out["speech"] and all("front" not in s for s in logos), state
        assert not any(s.get("tv") for s in rows[-1]["path"]), state
    out, rows, t = speak(tmp_path, monkeypatch, TV_TEXT, tv_state=None, heard=row(n, (7, 14.0)))    # no TV in Home Assistant
    assert "5 minutes" not in out["speech"] and all("front" not in s for s in rows[-1]["path"])


def test_the_switch_turns_it_off(env, tmp_path, monkeypatch):
    flip("tv_front_command", False, env)
    out, rows, t = speak(tmp_path, monkeypatch, TV_TEXT, heard=row(len(w(TV_TEXT)), (7, 14.0)))
    assert "5 minutes" not in out["speech"] and "tv_front_command" not in rows[-1]["tests"]
    assert st.BY_ID["tv_front_command"].default is True and set(st.BY_ID["tv_front_command"].where) == {"logos", "stt"}


def test_a_whole_request_the_handlers_take_is_done_whole_with_the_tv_on(env, tmp_path, monkeypatch):
    text = "Alexa, set a timer for 5 minutes"
    out, rows, t = speak(tmp_path, monkeypatch, text, heard=row(len(w(text)), (4, 14.0)))
    logos = next(s for s in rows[-1]["path"] if s["stage"] == "logos")
    assert "5 minutes" in out["speech"] and "front" not in logos


def test_the_front_is_looked_at_before_the_length_gate_which_would_have_dropped_it(env, tmp_path, monkeypatch):
    from pathlib import Path
    src = Path(vc.__file__).read_text()
    assert src.index("front = await front_try()") < src.index("speaker_gate.too_long(")


def test_the_agent_is_told_the_tv_is_on_only_when_it_is(env, tmp_path, monkeypatch):
    from tests.unit.test_voice_converse import FakeClient, FakeLinks, ev
    text = "Alexa, tell me a story about a dragon"

    def ask(tv_state, tests_off=()):
        for sid in tests_off:
            flip(sid, False, env)
        conf(tmp_path / ".config", "TTS_BIND=192.0.2.2\nANNOUNCE_ENTITY=assist_satellite.kitchen\n")
        FakeHA(monkeypatch, [tv(tv_state)] if tv_state else [])
        speaker_tv.forget()
        client = FakeClient([ev("token", "Once."), ev("run_completed", "Once.")])
        out, rows = _speak(tmp_path / ".config", monkeypatch, None, text, links=FakeLinks(client))
        return client.started[0][1]["instructions"], rows[-1]

    told, rec = ask("on")
    assert vc.TV_ON_RULE in told and told.index(vc.NOT_FOR_ME_RULE) < told.index(vc.TV_ON_RULE)
    assert next(s for s in rec["path"] if s["stage"] == "agent")["tv"] is True and "tv_tell_agent" in rec["tests"]
    assert len(vc.TV_ON_RULE.replace("[not for me]", "X").split(". ")) == 2          # two sentences
    for state in ("off", None):
        said, rec = ask(state)
        assert vc.TV_ON_RULE not in said and "tv" not in next(s for s in rec["path"] if s["stage"] == "agent")
    said, rec = ask("on", ("tv_tell_agent",))
    assert vc.TV_ON_RULE not in said and "tv_tell_agent" not in rec["tests"]


def test_the_tv_rule_is_in_no_personality_and_no_soul():
    from pathlib import Path
    root = Path(vc.__file__).resolve().parent.parent
    needle = "TV is on in the room"
    hits = [p for p in list((root / "gateway").rglob("*.py")) + list(root.glob("**/souls/**/*")) + list(root.glob("agents/**/*"))
            if p.is_file() and p.suffix in (".py", ".md", ".yaml", ".yml", ".txt") and needle in p.read_text(errors="ignore")
            and "tests" not in p.parts]
    assert [p.name for p in hits] == ["voice_converse.py"]


def test_the_records_hold_numbers_and_fixed_words_only():
    row_ = rr.clean(rr.speaker_record(agent="household", device="pe1", at=1.0, seconds=0.2, tried=["timer"], handler="timer",
                                      end="logos", front=9, listening={"listened": 9.0, "stopped": "pause", "tv": True,
                                                                       "firm": True, "trimmed": 3.0, "why": "opening_voice"}))
    heard = next(s for s in row_["path"] if s["stage"] == "heard")
    logos = next(s for s in row_["path"] if s["stage"] == "logos")
    assert heard["tv"] is True and heard["firm"] is True and heard["why"] == "opening_voice"
    assert logos["front"] is True and logos["dropped"] == 9
    refused = rr.clean(rr.speaker_record(agent="household", device="pe1", at=1.0, seconds=0.2, tried=["timer"], end="down",
                                         front=0, tv_told=True))
    logos = next(s for s in refused["path"] if s["stage"] == "logos")
    assert logos["front"] is False and "dropped" not in logos
    assert next(s for s in refused["path"] if s["stage"] == "agent")["tv"] is True
    junk = rr.clean({"path": [{"stage": "logos", "outcome": "done", "front": "turn on", "dropped": "words"},
                              {"stage": "heard", "tv": "yes", "firm": 1}]})
    assert junk["path"][0].get("front") is None and junk["path"][0].get("dropped") is None
    assert "tv" not in junk["path"][1] and "firm" not in junk["path"][1]
    lines = rr.steps(row_, "Home")
    assert any("taken for the TV" in x for x in lines) and any("TV was on" in x for x in lines)


def test_the_four_switches_and_where_each_runs():
    for sid, group, where in (("tv_front_command", "understanding", {"logos", "stt"}), ("tv_firm_trim", "hearing", {"stt"}),
                              ("tv_opening_voice", "hearing", {"stt"}), ("tv_tell_agent", "answering", {"logos"})):
        s = st.BY_ID[sid]
        assert s.default is True and s.kind == "switch" and s.group == group and set(s.where) == where, sid
        assert sid in st.IDS


def test_results_count_what_each_acted_on():
    now = 1_000_000.0

    def rec(at, tests, path):
        return {"at": at, "tests": tests, "outcome": "done", "where": "speaker", "device": "pe1", "path": path}
    rows = [rec(now - 100, ["tv_front_command"], [{"stage": "logos", "outcome": "done", "front": True, "dropped": 5}]),
            rec(now - 3000, ["tv_front_command"], [{"stage": "logos", "outcome": "no_match", "front": False}]),
            rec(now - 6000, ["tv_firm_trim"], [{"stage": "heard", "firm": True}]),
            rec(now - 9000, ["tv_opening_voice"], [{"stage": "heard", "why": "opening_voice"}]),
            rec(now - 12000, ["tv_tell_agent"], [{"stage": "agent", "tv": True}])]
    got = st.results(rows, now)["switches"]
    assert [got[k]["used"]["n"] for k in ("tv_front_command", "tv_firm_trim", "tv_opening_voice", "tv_tell_agent")] == [1, 1, 1, 1]


# ── telling the speech-to-text container (gateway/speaker_tv.py) ───────────────────────────────

def test_the_container_is_told_the_tv_state_every_few_seconds_only_while_a_switch_needs_it(env, tmp_path, monkeypatch):
    from gateway import stt_host
    conf(tmp_path / ".config", "TTS_BIND=192.0.2.2\nSTT_PORT=10300\nANNOUNCE_ENTITY=assist_satellite.kitchen\n")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / ".config"))
    monkeypatch.setenv("HOME", str(tmp_path))
    ha = FakeHA(monkeypatch, [tv("on")])
    told = []
    monkeypatch.setattr(stt_host, "send_tv", lambda on, env=None, timeout=2.0: told.append(on) or on)
    sleeps = []

    async def fake_sleep(s):
        sleeps.append(s)
    asyncio.run(speaker_tv.keep_told(None, sleep=fake_sleep, rounds=3))
    assert told == [True, True, True] and sleeps == [speaker_tv.TELL_EVERY_S] * 2
    assert all(m == "GET" for m, _ in ha.calls)                                   # only ever read
    for sid in speaker_tv.TELL_SWITCHES:
        flip(sid, False, env)
    told.clear()
    asyncio.run(speaker_tv.keep_told(None, sleep=fake_sleep, rounds=2))
    assert told == []                                                              # nothing needs it: nothing said, nothing read


def test_a_failing_container_is_never_the_dashboards_problem(env, tmp_path, monkeypatch):
    from gateway import stt_host
    conf(tmp_path / ".config", "TTS_BIND=192.0.2.2\nSTT_PORT=10300\nANNOUNCE_ENTITY=assist_satellite.kitchen\n")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / ".config"))
    FakeHA(monkeypatch, [tv("on")])

    def broken(*a, **k):
        raise OSError("down")
    monkeypatch.setattr(stt_host, "send_tv", broken)

    async def nap(s):
        pass
    asyncio.run(speaker_tv.keep_told(None, sleep=nap, rounds=2))


# ── the speech-to-text container (gateway/stt.py) ──────────────────────────────────────────────

def test_the_container_counts_the_tv_as_on_only_for_a_while_and_only_when_told():
    e = DeafEars("", "", "")
    assert e.tv_on() is False                                                      # never told: off
    assert e.set_tv(True, now=1000.0) is True and e.tv_on(1000.0 + stt.TV_STATE_TTL_S) is True
    assert e.tv_on(1000.0 + stt.TV_STATE_TTL_S + 1) is False                       # a dashboard that stopped: off
    assert e.set_tv("yes", now=1001.0) is False and e.set_tv(1, now=1001.0) is False   # only a plain true is on
    e.set_tv(True)
    e.set_tv(False)
    assert e.tv_on() is False


def test_the_tv_door_needs_the_token_and_answers_the_state():
    import threading
    import urllib.request
    from http.server import ThreadingHTTPServer
    e = DeafEars("", "", "")
    server = ThreadingHTTPServer(("127.0.0.1", 0), stt.make_http("tok", stt.Heard(), lambda p: {}, lambda: [], None, None, e.set_tv))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"

    def post(body, token="tok"):
        req = urllib.request.Request(base + "/tv", data=json.dumps(body).encode(), method="POST",
                                     headers={"Authorization": f"Bearer {token}"})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, json.load(r)
        except urllib.error.HTTPError as err:
            return err.code, None
    try:
        assert post({"on": True}, token="nope")[0] == 401 and e.tv_on() is False
        assert post({"on": True}) == (200, {"on": True}) and e.tv_on() is True
        assert post({"on": "true"}) == (200, {"on": False}) and e.tv_on() is False
    finally:
        server.shutdown()


# the firmer trim

def test_with_the_tv_on_a_tv_ten_to_nineteen_db_down_is_dropped_that_the_usual_care_kept():
    for under in (10, 12, 14):
        audio = take(sound(3.0, -12), room(0.8), sound(6.0, -12 - under, seed=1))
        assert stt.find_trim(audio, firm=True) == (int(3.3 * vp.RATE), "quieter"), under
    audio = take(sound(3.0, -12), room(0.8), sound(6.0, -22, seed=1))
    assert stt.find_trim(audio) == (len(audio), "")                                # the cautious values keep a TV 10 dB down
    audio = take(sound(3.0, -12), room(0.8), sound(6.0, -18, seed=1))              # 6 dB: neither
    assert stt.find_trim(audio, firm=True) == (len(audio), "")


def test_the_firmer_trim_still_keeps_a_voice_going_on_and_a_soft_last_word():
    going_on = take(sound(1.5, -12), room(0.9), sound(2.0, -21, seed=1), room(5.0))        # 9 dB softer: still them
    assert stt.find_trim(going_on, firm=True) == (int(4.4 * vp.RATE), "quieter") or stt.find_trim(going_on, firm=True)[0] >= int(4.4 * vp.RATE)
    last_word = take(sound(2.0, -12), room(0.7), sound(0.8, -26, seed=1), room(1.0))       # soft afterthought, then the wait
    assert stt.find_trim(last_word, firm=True) == (len(last_word), "")
    assert stt.find_trim(last_word) == (len(last_word), "")


def test_the_usual_values_are_exactly_as_before_for_firm_false():
    a = take(sound(2.0, -12), room(0.8), sound(6.0, -32, seed=1))
    assert stt.find_trim(a) == stt.find_trim(a, None, False) == (int(2.3 * vp.RATE), "quieter")


def ears_with(tv_on, **tests):
    e = DeafEars("", "", "")
    e.tests = dict(tests)
    if tv_on is not None:
        e.set_tv(tv_on)
    return e


def test_hear_changes_nothing_when_the_tv_is_off_or_unknown():
    audio = take(sound(3.0, -12), room(0.8), sound(6.0, -22, seed=1))               # a TV the usual care keeps
    for tv_state in (None, False):
        text, emb, q = ears_with(tv_state).hear(pcm_of(audio), vp.RATE, 2, 1)
        assert q["trimmed"] == 0.0 and "tv" not in q and "front" not in q and "firm" not in q, tv_state
    text, emb, q = ears_with(True).hear(pcm_of(audio), vp.RATE, 2, 1)
    assert q["trimmed"] == 6.5 and q["why"] == "quieter" and q["tv"] is True and q["firm"] is True
    text, emb, q = ears_with(True, tv_firm_trim=False).hear(pcm_of(audio), vp.RATE, 2, 1)
    assert q["trimmed"] == 0.0 and q["tv"] is True and "firm" not in q                # its own switch
    text, emb, q = ears_with(True, stt_trim=False).hear(pcm_of(audio), vp.RATE, 2, 1)
    assert q["trimmed"] == 0.0                                                          # the trim's own switch wins


def test_the_cautious_trim_is_asked_first_so_a_cut_it_makes_is_not_called_firm():
    audio = take(sound(2.0, -12), room(0.8), sound(6.0, -32, seed=1))
    text, emb, q = ears_with(True).hear(pcm_of(audio), vp.RATE, 2, 1)
    assert q["trimmed"] == 6.5 and q["tv"] is True and "firm" not in q


# the voice that said the name

def voice(seconds, freq, seed=0, db=-14):
    """A "voice": a tone with syllables, so two are told apart by their pitch alone (same level, no pause between)."""
    import numpy as np
    n = int(seconds * vp.RATE)
    t = np.arange(n) / vp.RATE
    wave = np.sin(2 * np.pi * freq * t + seed) * (0.55 + 0.45 * np.sin(2 * np.pi * 4 * t + seed))
    return (wave * 10 ** (db / 20)).astype(np.float32)


def pitch_embedding(audio):
    """Stands in for the voice model: the embedding says how often the sound crosses zero (its pitch)."""
    import numpy as np
    a = np.asarray(audio, dtype=np.float64)
    zc = float(np.mean(np.abs(np.diff(np.sign(a))) > 0))
    return [1.0, 0.0] if zc < 0.05 else [0.0, 1.0]


class VoiceEars(DeafEars):
    def embed(self, audio):
        return pitch_embedding(audio)


def test_a_later_stretch_in_another_voice_is_dropped_with_no_pause_in_loudness():
    audio = take(voice(3.0, 200), voice(8.0, 1500, seed=1))                       # same level, no gap: only the voice changes
    assert stt.find_trim(audio, firm=True) == (len(audio), "")                     # no pause, no loudness difference: the trim sees nothing
    keep, why = stt.opening_voice(audio, pitch_embedding)
    assert why == "opening_voice" and 3.0 <= keep / vp.RATE <= 4.6                  # never before the request's end
    flat = take(voice(3.0, 200), voice(8.0, 1500, seed=1))
    same = take(voice(3.0, 200), voice(8.0, 200, seed=1))
    assert stt.opening_voice(same, pitch_embedding) == (len(same), "")             # the same voice all along


def test_the_voice_needs_two_stretches_in_a_row_and_enough_sound_or_nothing_is_dropped():
    one_stretch = take(voice(3.0, 200), voice(2.0, 1500, seed=1))                    # only one stretch to compare
    assert stt.opening_voice(one_stretch, pitch_embedding) == (len(one_stretch), "")
    short_ref = take(voice(1.2, 200), room(0.8), voice(8.0, 1500, seed=1))           # a short request: too little to tell
    assert stt.opening_voice(short_ref, pitch_embedding) == (len(short_ref), "")
    broken_run = take(voice(2.5, 200), voice(2.0, 1500, seed=1), voice(2.0, 200, seed=2), voice(2.0, 1500, seed=3))
    assert stt.opening_voice(broken_run, pitch_embedding) == (len(broken_run), "")   # not two in a row
    quiet_between = take(voice(3.0, 200), voice(2.0, 1500, seed=1), room(2.0, db=-80), voice(2.0, 1500, seed=3))
    assert stt.opening_voice(quiet_between, pitch_embedding) == (len(quiet_between), "")   # a stretch with no sound breaks the run

    def broken(a):
        raise RuntimeError("no model")
    audio = take(voice(3.0, 200), voice(8.0, 1500, seed=1))
    assert stt.opening_voice(audio, broken) == (len(audio), "")
    assert stt.opening_voice(audio, lambda a: None) == (len(audio), "")


def test_it_embeds_at_most_five_times_and_never_says_who():
    calls = []

    def emb(a):
        calls.append(len(a))
        return [1.0, 0.0]
    stt.opening_voice(take(voice(3.0, 200), voice(14.0, 200, seed=1)), emb)
    assert len(calls) == 1 + stt.OPEN_WINDOWS


def test_hear_uses_the_voice_only_with_the_tv_on_and_its_switch_on():
    audio = take(voice(3.0, 200), voice(8.0, 1500, seed=1))
    for tv_state, tests, trimmed in ((True, {}, 8.0), (False, {}, 0.0), (None, {}, 0.0), (True, {"tv_opening_voice": False}, 0.0)):
        e = VoiceEars("", "", "")
        e.tests = tests
        if tv_state is not None:
            e.set_tv(tv_state)
        text, emb, q = e.hear(pcm_of(audio), vp.RATE, 2, 1)
        if trimmed:
            assert q["why"] == "opening_voice" and 5.9 <= q["trimmed"] <= 8.1 and q["tv"] is True
        else:
            assert q["trimmed"] == 0.0 and q.get("why") is None


# the boundaries a front command is judged by

def test_the_bounds_are_found_for_a_pause_and_for_a_level_that_falls_and_stays():
    pause = take(sound(2.0, -12), room(0.6), sound(5.0, -14, seed=1))
    b = stt.find_bounds(pause)
    assert len(b) == 1 and 1.8 <= b[0]["start"] <= 2.2 and b[0]["drop"] < 4                 # a pause: and the rest as loud
    drop = take(sound(2.0, -12), sound(6.0, -26, seed=1))
    b = stt.find_bounds(drop)
    assert len(b) == 1 and b[0]["drop"] > 10 and 1.8 <= b[0]["start"] <= 2.5               # no pause, a fall in loudness
    assert stt.find_bounds(take(sound(8.0, -12))) == [] and stt.find_bounds(room(0.0)) == []
    assert stt.find_bounds(take(sound(2.0, -12), room(0.8), sound(0.5, -26, seed=1), room(0.4))) == []   # HA's wait: too little after
    many = take(sound(2.0, -12), *[p for k in range(6) for p in (room(0.6), sound(1.0, -30, seed=k))])
    assert len(stt.find_bounds(many)) <= stt.FRONT_MAX


def test_bounds_become_word_counts_only_when_the_words_agree():
    tokens = ["▁balcony", "▁lights", "▁on", ".", "▁he", "▁said", "▁so"]
    starts = [0.1, 0.5, 0.9, 1.2, 2.6, 3.0, 3.4]
    durs = [0.3, 0.3, 0.2, 0.05, 0.3, 0.3, 0.2]
    bounds = [{"start": 1.3, "gap": 1.3, "drop": 12.0}]
    got = stt.front_words(bounds, (tokens, starts, durs), 0.0, 0.0, "Balcony lights on. He said so")
    assert got == {"n": 6, "bounds": [{"words": 3, "gap": 1.3, "drop": 12.0}]}
    assert stt.front_words(bounds, (tokens, starts, durs), 0.0, 0.0, "Balcony lights on. He said so now") is None   # words differ
    assert stt.front_words(bounds, None, 0.0, 0.0, "x") is None and stt.front_words([], (tokens, starts, durs), 0, 0, "x") is None
    inside = [{"start": 0.55, "gap": 0.3, "drop": 12.0}]                        # through the middle of a word
    assert stt.front_words(inside, (tokens, starts, durs), 0.0, 0.0, "Balcony lights on. He said so") is None
    with_name = stt.front_words([{"start": 1.8, "gap": 0.8, "drop": 9.0}], (["▁Alexa"] + tokens, [0.0] + [t + 0.5 for t in starts],
                                                                                        [0.3] + durs), 0.0, 0.4, "Balcony lights on. He said so")
    assert with_name["n"] == 6 and with_name["bounds"][0]["words"] == 3                     # the name is not counted


def test_hear_gives_the_bounds_only_with_the_tv_on_and_the_switch_on():
    class Timed(DeafEars):
        def transcribe(self, audio):
            self.last_timed = (["▁set", "▁a", "▁timer", ".", "▁he", "▁said", "▁so"], [0.1, 0.4, 0.7, 1.0, 2.6, 3.0, 3.4],
                               [0.2, 0.2, 0.2, 0.05, 0.3, 0.3, 0.2])
            return "Set a timer. He said so"
    audio = take(sound(1.6, -12), room(0.6), sound(5.0, -20, seed=1))              # a TV 8 dB down: not cut, so a boundary
    for tv_state, tests, expect in ((True, {}, True), (False, {}, False), (None, {}, False), (True, {"tv_front_command": False}, False)):
        e = Timed("", "", "")
        e.tests = tests
        if tv_state is not None:
            e.set_tv(tv_state)
        text, emb, q = e.hear(pcm_of(audio), vp.RATE, 2, 1)
        assert ("front" in q) is expect, (tv_state, tests)
        if expect:
            assert q["front"]["n"] == 6 and q["front"]["bounds"][0]["words"] == 3 and q["front"]["bounds"][0]["drop"] > 5
            assert "Set a timer" not in json.dumps({k: v for k, v in q.items() if k != "front"})
    e = Timed("", "", "")
    e.set_tv(True)
    text, emb, q = e.hear(pcm_of(audio), vp.RATE, 2, 1, stopped="complete", upto=len(audio) // 2)
    assert "front" not in q                                                                  # Logos ended the turn itself


def test_in_french_the_command_at_the_front_is_done_and_a_longer_request_is_not_cut(env, tmp_path, monkeypatch):
    fr = "Alexa, mets un minuteur de cinq minutes. Il a dit qu'il ne reviendrait jamais ici"
    n = len(w(fr))
    out, rows, t = speak(tmp_path, monkeypatch, fr, heard=row(n, (7, 14.0)))
    logos = next(s for s in rows[-1]["path"] if s["stage"] == "logos")
    assert logos["front"] is True and logos["dropped"] == n - 7 and logos["handler"] == "timer"
    assert "minute" in out["speech"].lower()
    seen = []
    orig = vc._front_chain

    async def spy(*a, **k):
        seen.append(a[3])
        return await orig(*a, **k)
    monkeypatch.setattr(vc, "_front_chain", spy)
    longer = "Alexa, mets un minuteur de cinq minutes et dis-moi quand les pâtes sont prêtes"
    out, rows, t = speak(tmp_path / "two", monkeypatch, longer, heard=row(len(w(longer)), (7, 8.0)))
    assert seen == []
