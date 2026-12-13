"""The house speaker wakes to each agent's name (Voice VW.1): the wake word server's choices
(gateway/wake.py), its container and the names file (gateway/wake_host.py), and how
voice/converse picks the agent that was called."""
import json
import re
import types
from pathlib import Path

import pytest

from gateway import wake, wake_host

REPO = Path(__file__).resolve().parents[2]


# ── The image ───────────────────────────────────────────────────────────────


@pytest.fixture(autouse=True)
def _fresh_follow_ups():
    """voice_converse remembers follow-ups per speaker across requests: each test starts with none."""
    from gateway import voice_converse
    voice_converse._chains.clear()
    yield
    voice_converse._chains.clear()

def test_the_image_is_pinned_and_checks_the_model():
    text = (REPO / "infra/wake/Dockerfile").read_text()
    assert re.search(r"^FROM python@sha256:[0-9a-f]{64}$", text, re.M)
    assert re.search(r"KWS_SHA256=[0-9a-f]{64}\b", text) and "sha256sum -c" in text
    for pin in ("sherpa-onnx==", "sentencepiece==", "wyoming=="):
        assert pin in text
    assert "USER 10000:10000" in text


# ── gateway/wake.py: names into keywords ────────────────────────────────────

def test_names_are_spelled_the_way_the_model_knows_them():
    assert wake.spell("Hey Juno") == "HEY JUNO"
    assert wake.spell("Béla") == "BELA"
    assert wake.spell("  hey,  Home! ") == "HEY HOME"
    assert wake.phrase_id("Hey Juno") == "hey_juno"
    assert wake.phrase_id("Hey Béla") == wake_host._id("Hey Béla") == "hey_bela"
    assert wake.phrase_id("!!") == ""


def test_keyword_lines_carry_each_phrases_threshold():
    phrases = wake.clean_phrases([{"phrase": "Hey Juno", "agent": "gary", "threshold": 0.3},
                                  {"phrase": "Juno", "agent": "gary"}])
    pieces = {"HEY JUNO": ["▁HE", "Y", "▁F", "IN", "N"], "JUNO": ["▁F", "IN", "N"]}
    lines = wake.keyword_lines(phrases, lambda t: pieces[t])
    assert lines == ["▁HE Y ▁F IN N :1 #0.3 @hey_juno", "▁F IN N :1 #0.25 @juno"]


def test_bad_rows_in_the_names_file_are_left_out():
    rows = [{"phrase": "Hey Juno", "agent": "gary"}, {"phrase": "hey juno", "agent": "bela"},   # repeat
            {"phrase": "", "agent": "x"}, {"phrase": "Home"}, "junk", {"phrase": "logos any", "agent": "x"},
            {"phrase": "Hey Home", "agent": "household", "threshold": "high"},
            {"phrase": "Bob", "agent": "b", "threshold": 7}]
    out = wake.clean_phrases(rows)
    assert [(p["id"], p["agent"]) for p in out] == [("hey_juno", "gary"), ("hey_home", "household"), ("bob", "b")]
    assert out[1]["threshold"] == wake.THRESHOLD and out[2]["threshold"] == wake.MAX_THRESHOLD


def test_which_names_to_listen_for_and_what_to_report():
    phrases = [{"id": "hey_juno"}, {"id": "hey_home"}]
    assert wake.wanted(None, phrases) == phrases
    assert wake.wanted([wake.ANY], phrases) == phrases
    assert wake.wanted(["hey_home"], phrases) == [{"id": "hey_home"}]
    # Home Assistant drops a detection named other than what it asked for
    assert wake.reported_name([wake.ANY], "hey_juno") == wake.ANY
    assert wake.reported_name(None, "hey_juno") == "hey_juno"
    assert wake.reported_name(["hey_juno"], "hey_juno") == "hey_juno"


def test_heard_keeps_a_few_recent_detections(tmp_path):
    path = str(tmp_path / "heard.json")
    wake.note_heard(path, {"agent": "gary", "phrase": "Hey Juno"}, now=1000.0)
    for i in range(wake.KEEP_HEARD + 3):
        wake.note_heard(path, {"agent": "household", "phrase": "Hey Home"}, now=1100.0 + i)
    rows = json.loads(Path(path).read_text())["heard"]
    assert len(rows) == wake.KEEP_HEARD and all(r["agent"] == "household" for r in rows)   # old one dropped
    assert oct(Path(path).stat().st_mode & 0o777) == "0o644"


def test_pcm_becomes_floats():
    import struct
    out = wake.pcm_to_float(struct.pack("<3h", 0, 16384, -32768) + b"\x01")   # odd byte ignored
    assert list(out) == [0.0, 0.5, -1.0]


# ── gateway/wake_host.py: the names ─────────────────────────────────────────

class Defs:
    def __init__(self, defs):
        self.defs = defs

    def defined(self):
        return sorted(self.defs)

    def load(self, name):
        if self.defs[name] is None:
            raise ValueError("broken yaml")
        return self.defs[name]


def test_each_name_gives_hey_and_bare_with_their_thresholds():
    rows = wake_host.phrases_of("gary", {"speaker_name": "Juno"})
    assert rows == [{"phrase": "Hey Juno", "agent": "gary", "threshold": wake_host.HEY_THRESHOLD},
                    {"phrase": "Juno", "agent": "gary", "threshold": wake_host.BARE_THRESHOLD}]
    assert wake_host.phrases_of("bench", {}) == []


def test_speaker_wake_chooses_the_phrases():
    rows = wake_host.phrases_of("household", {"speaker_name": "Home", "speaker_wake": {"Hey Home": 0.2}})
    assert rows == [{"phrase": "Hey Home", "agent": "household", "threshold": 0.2}]
    rows = wake_host.phrases_of("gary", {"speaker_name": "Juno", "speaker_wake": ["Hey Juno", "Okay Juno"]})
    assert [r["phrase"] for r in rows] == ["Hey Juno", "Okay Juno"]
    with pytest.raises(wake_host.WakeError):
        wake_host.phrases_of("gary", {"speaker_name": "Juno", "speaker_wake": {"Juno": "loud"}})


def test_a_name_two_agents_share_wakes_neither():
    out = wake_host.all_phrases({"a": {"speaker_name": "Sam"}, "b": {"speaker_name": "Sam", "speaker_wake": ["Sam"]},
                                 "c": {"speaker_name": "Home"}})
    assert [(r["phrase"], r["agent"]) for r in out] == [("Hey Sam", "a"), ("Hey Home", "c"), ("Home", "c")]


def test_the_shipped_agents_have_names():
    import yaml
    sam = yaml.safe_load((REPO / "agents/examples/person.yaml").read_text())
    home = yaml.safe_load((REPO / "agents/household.yaml").read_text())
    assert sam["speaker_name"] == "Zephyr" and home["speaker_name"] == "Home"
    # a person's agent wakes to "Hey <name>" only: a short bare name can wake on everyday words
    assert {r["phrase"] for r in wake_host.all_phrases({"sam": sam, "household": home})} == {"Hey Zephyr", "Hey Home"}


def test_names_file_is_written_only_where_the_wake_words_are_set_up(tmp_path):
    env = {"HOME": str(tmp_path)}
    rt = Defs({"gary": {"speaker_name": "Juno"}, "household": {"speaker_name": "Home"}, "broken": None, "dev": {}})
    assert wake_host.write_names(rt, env) is None
    assert not wake_host.state_dir(env).exists()
    phrases = wake_host.write_names(rt, env, create=True)
    path = wake_host.state_dir(env) / "names.json"
    assert json.loads(path.read_text())["phrases"] == phrases and len(phrases) == 4
    mtime = path.stat().st_mtime_ns
    wake_host.write_names(rt, env)                                   # unchanged: not rewritten (no reload)
    assert path.stat().st_mtime_ns == mtime
    rt.defs["gary"] = {"speaker_name": "Rowan"}                      # renamed: the file follows
    wake_host.write_names(rt, env)
    assert "Hey Rowan" in path.read_text() and "Juno" not in path.read_text()
    # and the container reads it the same way
    assert {p["id"] for p in wake.clean_phrases(json.loads(path.read_text())["phrases"])} == \
        {"hey_rowan", "rowan", "hey_home", "home"}


# ── gateway/wake_host.py: the container ─────────────────────────────────────

def env_for(tmp_path, text=None):
    if text is not None:
        (tmp_path / ".config/logos").mkdir(parents=True, exist_ok=True)
        (tmp_path / ".config/logos/speaker").write_text(text)
    return {"HOME": str(tmp_path)}


def test_settings_need_wake_port(tmp_path):
    assert wake_host.settings(env_for(tmp_path)) is None
    assert wake_host.settings(env_for(tmp_path, "TTS_BIND=192.0.2.20\n")) is None        # speaker voices only
    assert wake_host.settings(env_for(tmp_path, "TTS_BIND=192.0.2.20\nWAKE_PORT=10400\n")) == \
        {"bind": "192.0.2.20", "port": 10400, "gain": False}
    assert wake_host.settings(env_for(tmp_path, "TTS_BIND=192.0.2.20\nWAKE_PORT=10400\nWAKE_GAIN=1\n"))["gain"] is True
    assert wake_host.settings(env_for(tmp_path, "TTS_BIND=192.0.2.20\nWAKE_BIND=0.0.0.0\nWAKE_PORT=1\n"))["bind"] == "0.0.0.0"
    for bad in ("TTS_BIND=lan\nWAKE_PORT=10400\n", "TTS_BIND=192.0.2.20\nWAKE_PORT=99999\n"):
        with pytest.raises(wake_host.WakeError):
            wake_host.settings(env_for(tmp_path, bad))


class Runner:
    def run(self, argv, **kw):
        return types.SimpleNamespace(returncode=0)

    def sleep(self, s):
        pass


class Runtime(Defs):
    def __init__(self, defs, running=""):
        super().__init__(defs)
        self.runner, self.argvs, self.running = Runner(), [], running

    def run(self, argv, check=True, input=None):
        self.argvs.append(argv)
        return self.running if argv[:2] == ["docker", "ps"] else ""


def test_up_runs_it_locked_down_and_writes_the_names(tmp_path):
    rt = Runtime({"gary": {"speaker_name": "Juno"}})
    env = env_for(tmp_path, "TTS_BIND=192.0.2.20\nWAKE_PORT=10400\n")
    probed = []
    assert wake_host.WakeHost(rt, env, probe=lambda a: probed.append(a) or True, user="1000:1000").up() is True
    run = " ".join(next(a for a in rt.argvs if a[:2] == ["docker", "run"]))
    for part in ("--read-only", "--cap-drop ALL", "no-new-privileges", "--dns 127.0.0.1", "--user 1000:1000",
                 "-p 192.0.2.20:10400:10400", "wake.py:/app/wake.py:ro", "--memory 512m", "--cpus 1"):
        assert part in run
    assert probed == [("192.0.2.20", 10400)]
    assert "Hey Juno" in (wake_host.state_dir(env) / "names.json").read_text()


def test_a_steady_gain_reaches_the_container(tmp_path):
    """WAKE_FIXED_DB in ~/.config/logos/speaker is passed to the container (gateway/wake.py fixed_db reads it there);
    left out, nothing is passed and the settings are as before."""
    assert "fixed_db" not in wake_host.settings(env_for(tmp_path, "TTS_BIND=192.0.2.20\nWAKE_PORT=10400\nWAKE_FIXED_DB=0\n"))
    assert wake_host.settings(env_for(tmp_path, "TTS_BIND=192.0.2.20\nWAKE_PORT=10400\nWAKE_FIXED_DB=99\n"))["fixed_db"] == 36.0
    with pytest.raises(wake_host.WakeError):
        wake_host.settings(env_for(tmp_path, "TTS_BIND=192.0.2.20\nWAKE_PORT=10400\nWAKE_FIXED_DB=loud\n"))
    for text, part in (("WAKE_FIXED_DB=18\n", "WAKE_FIXED_DB=18"), ("", None)):
        rt = Runtime({"gary": {"speaker_name": "Juno"}})
        env = env_for(tmp_path, "TTS_BIND=192.0.2.20\nWAKE_PORT=10400\n" + text)
        assert wake_host.WakeHost(rt, env, probe=lambda a: True, user="1000:1000").up() is True
        argv = next(a for a in rt.argvs if a[:2] == ["docker", "run"])
        fixed = [a for a in argv if a.startswith("WAKE_FIXED_DB=")]
        assert fixed == ([part] if part else [])
    assert wake.fixed_db({"WAKE_FIXED_DB": "18"}) == 18.0                 # and read there as such


def test_up_when_off_starts_nothing(tmp_path):
    rt = Runtime({"gary": {"speaker_name": "Juno"}})
    assert wake_host.WakeHost(rt, env_for(tmp_path, "TTS_BIND=192.0.2.20\n")).up() is None
    assert rt.argvs == [] and not wake_host.state_dir(env_for(tmp_path)).exists()


# ── Who was called ──────────────────────────────────────────────────────────

@pytest.fixture
def heard(tmp_path):
    wake_host.forget()
    env = {"HOME": str(tmp_path)}
    folder = wake_host.state_dir(env)
    folder.mkdir(parents=True)

    def write(*rows):
        (folder / "heard.json").write_text(json.dumps({"heard": list(rows)}))
    yield env, write
    wake_host.forget()


def test_the_name_just_heard_picks_the_agent_once(heard):
    env, write = heard
    write({"agent": "gary", "phrase": "Hey Juno", "at": 1000.0})
    assert wake_host.agent_for("", env, now=1005.0) == "gary"
    assert wake_host.agent_for("", env, now=1006.0) is None            # used: a typed request later is Home's


def test_a_stale_detection_is_ignored(heard):
    env, write = heard
    write({"agent": "gary", "phrase": "Hey Juno", "at": 1000.0})
    assert wake_host.agent_for("", env, now=1000.0 + wake_host.HEARD_S + 1) is None


def test_the_latest_name_wins(heard):
    env, write = heard
    write({"agent": "gary", "at": 1000.0}, {"agent": "household", "at": 1003.0})
    assert wake_host.agent_for("", env, now=1004.0) == "household"
    assert wake_host.agent_for("", env, now=1005.0) is None             # the older one was superseded


def test_a_follow_up_stays_with_the_agent_called(heard):
    env, write = heard
    write({"agent": "gary", "at": 1000.0})
    assert wake_host.agent_for("conv-1", env, now=1004.0) == "gary"
    assert wake_host.agent_for("conv-1", env, now=1030.0) == "gary"     # no new wake word: same conversation
    assert wake_host.agent_for("conv-2", env, now=1031.0) is None
    write({"agent": "gary", "at": 1000.0}, {"agent": "household", "at": 1040.0})
    assert wake_host.agent_for("conv-1", env, now=1041.0) == "household"   # a new name moves it
    assert wake_host.agent_for("conv-1", env, now=1041.0 + wake_host.CONVERSATION_S + 1) is None


def test_no_file_no_agent(tmp_path):
    wake_host.forget()
    assert wake_host.agent_for("x", {"HOME": str(tmp_path)}) is None


def test_voice_converse_answers_with_the_agent_called(heard, monkeypatch, tmp_path):
    from aiohttp import web
    from gateway import voice_converse as vc
    from tests.unit.test_voice_converse import FakeClient, FakeLinks, _post, ev
    env, write = heard
    monkeypatch.setenv("HOME", env["HOME"])
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.delenv("XDG_STATE_HOME", raising=False)
    monkeypatch.delenv("LOGOS_VOICE_AGENT", raising=False)
    links = FakeLinks(FakeClient([ev("run_completed", "Ten past four.")]))
    vc._chains.clear()

    def app():
        a = web.Application()
        a["agent_links"] = links
        vc.register(a)
        return a
    auth = {"Authorization": f"Bearer {vc.token()}"}
    import time
    write({"agent": "gary", "phrase": "Hey Juno", "at": time.time()})
    status, out = _post(app, auth, {"text": "what is on tonight", "device_id": "pe1", "conversation_id": "c1"})
    assert status == 200 and out["agent"] == "gary" and out["conversation_id"].startswith("voice-gary-pe1-")
    status, out = _post(app, auth, {"text": "and tomorrow?", "device_id": "pe1", "conversation_id": "c1"})
    assert out["agent"] == "gary"                                        # the follow-up stays with Juno
    status, out = _post(app, auth, {"text": "lights off", "device_id": "pe1", "conversation_id": "c2"})
    assert out["agent"] == "household"                                   # nobody named: Home
    assert links.asked == ["gary", "gary", "household"]
    status, out = _post(app, auth, {"text": "and the hall", "device_id": "pe1", "conversation_id": "c2"})
    assert links.asked == ["gary", "gary", "household", "household"]     # a third in a row (10 Dec: three, was two)
    status, out = _post(app, auth, {"text": "and the study", "device_id": "pe1", "conversation_id": "c2"})
    assert out["speech"] == "" and out["continue"] is False   # a fourth in a row without a name: not answered (1 Dec)
    assert links.asked == ["gary", "gary", "household", "household"]


def test_quiet_speech_is_raised_and_silence_is_left_alone():
    import array, math
    from gateway import wake
    rate = 16000

    def tone(db, s=0.1):
        a = 10 ** (db / 20) * math.sqrt(2)
        return array.array("f", (a * math.sin(2 * math.pi * 300 * i / rate) for i in range(int(rate * s))))
    g = wake.Gain()
    t = 0.0
    for _ in range(20):                                  # far speech at -45 dBFS: raised towards -24, by at most 18 dB
        out = g(tone(-45), rate, t)
        t += 0.1
    assert 17.5 <= g.db <= 18.0 and wake.Gain.level(out) > -28
    g2 = wake.Gain()
    for i in range(20):                                  # a quiet room (-70 dBFS) is not turned into hiss
        out = g2(tone(-70), rate, i * 0.1)
    assert g2.db == 0.0
    g3 = wake.Gain()
    for i in range(20):                                  # speech already loud enough is never turned down
        g3(tone(-12), rate, i * 0.1)
    assert g3.db == 0.0
    g4 = wake.Gain(on=False)
    x = tone(-45)
    assert g4(x, rate, 0.0) is x



def test_a_loud_name_after_a_murmuring_room_is_not_clipped():
    """2 Dec: "Hey Home" said loudly was missed; at room level it was fine. The room's murmur had the gain at its
    top, and the loud name came in raised by up to 18 dB and clipped."""
    import array, math
    from gateway import wake
    rate, chunk = 16000, 1024                            # Wyoming's usual chunk: 64 ms

    def tone(db, n):
        a = 10 ** (db / 20) * math.sqrt(2)
        return array.array("f", (a * math.sin(2 * math.pi * 300 * i / rate) for i in range(n)))
    g, t = wake.Gain(), 0.0
    for _ in range(60):                                  # four seconds of a murmuring room (-50 dBFS): raised
        g(tone(-50, chunk), rate, t); t += chunk / rate
    assert g.db > 15
    loud = tone(-8, chunk)                               # then the name, loud
    out = g(loud, rate, t)
    assert max(abs(x) for x in out) < 0.95               # nothing clipped
    assert g.db < 1.0                                    # the gain came down at once
    for _ in range(3):                                   # and goes back up slowly afterwards
        t += chunk / rate; g(tone(-50, chunk), rate, t)
    assert g.db <= 3 * wake.Gain.STEP_DB + 0.01

# ── the second check (28 Nov) ───────────────────────────────────────────────

def test_the_name_is_found_in_what_speech_to_text_heard():
    from gateway import wake
    assert wake.name_words("Hey Juno") == ["juno"] and wake.name_words("Hey Home") == ["home"]
    assert wake.name_words("Juno") == ["juno"]
    for heard in ("Hey Juno.", "hey juna", "Hey, Juno's", "Hi Juno", "Ajuno what", "OK Juno"):
        assert wake.says_name(heard, "Hey Juno"), heard
    # 28 Nov: in a conversation, "thing", "fine" or a bare name are not a call.
    for heard in ("", "Hey.", "the fun bit", "I'm in", "been there", "Hey, how are you?", "the thing is",
                  "a June day", "I think so", "Juno said so", "it's fine", "hey, that thing"):
        assert not wake.says_name(heard, "Hey Juno"), heard
    assert wake.says_name("Juno", "Juno") and wake.says_name("juna", "Juno")
    assert wake.says_name("hey home", "Hey Home") and not wake.says_name("hey hello", "Hey Home")
    assert wake.says_name("hey luna", "Hey Luna") and not wake.says_name("a mirror", "Hey Luna")


def test_a_long_uncommon_bare_name_has_the_second_check():
    """6 Dec: "Alexa" from one person of the house woke the speaker 6 times in 16 though speech-to-text wrote
    "Alexa" every time: a bare name had no second check at all."""
    from gateway import wake, wake_host
    rows = wake_host.phrases_of("household", {"speaker_name": "Alexa", "speaker_wake": {"Alexa": 0.25}})
    assert rows == [{"phrase": "Alexa", "agent": "household", "threshold": 0.25, "check": True}]
    for name in ("Juno", "Luna", "Home", "Computer", "Maison"):     # short, or an ordinary word: first spotter only
        assert "check" not in wake_host.phrases_of("a", {"speaker_name": name, "speaker_wake": [name]})[0], name
    assert "check" not in wake_host.phrases_of("a", {"speaker_name": "Alexa", "speaker_wake": ["Hey Alexa"]})[0]
    kept = wake.clean_phrases(rows + [{"phrase": "Juno", "agent": "g", "check": "yes"}])
    assert kept[0]["check"] is True and "check" not in kept[1]
    assert wake.second_check(kept[0]) and not wake.second_check(kept[1])
    assert wake.second_check({"phrase": "Hey Juno"})                 # a phrase with a call: always
    assert wake.bare("Alexa") and not wake.bare("Hey Alexa")
    w = wake.willing_phrase(kept[0])                                 # more willing still: the words decide
    assert (w["threshold"], w["boost"]) == (wake.BARE_LENIENT_THRESHOLD, wake.BARE_LENIENT_BOOST)
    w = wake.willing_phrase({"phrase": "Hey Juno", "threshold": 0.1, "boost": 1.0})
    assert (w["threshold"], w["boost"]) == (wake.LENIENT_THRESHOLD, wake.LENIENT_BOOST)


def test_the_second_check_of_a_bare_name_wants_the_name_itself():
    from gateway import wake
    for heard in ("Alexa.", "Alexa?", "alexa", "Alexa. Alexa", "so, Alexa", "a lexa", "Alexa's"):
        assert wake.heard_name(heard, "Alexa"), heard
    for heard in ("", "Alex", "Alexander", "a lexus", "Alexis said", "I like that", "election"):
        assert not wake.heard_name(heard, "Alexa"), heard
    assert not wake.says_bare("fine", "Juno") and wake.says_name("juna", "Juno")     # says_name stays as it was
    assert wake.heard_name("hey juna", "Hey Juno")                                    # and a call's check too


def test_the_check_address_and_audio_for_it():
    from gateway import wake
    assert wake.check_address({"WAKE_CHECK": "192.0.2.5:10300"}) == ("192.0.2.5", 10300)
    assert wake.check_address({"WAKE_CHECK": ""}) is None and wake.check_address({"WAKE_CHECK": "x:no"}) is None
    pcm = wake.float_to_pcm([0.0, 0.5, -1.0, 2.0])
    assert len(pcm) == 8 and list(wake.pcm_to_float(pcm))[1] > 0.49


def test_the_wake_container_is_told_where_speech_to_text_is(tmp_path, monkeypatch):
    from gateway import wake_host
    src = open(wake_host.__file__).read()
    assert "WAKE_CHECK=" in src and "stt_host.settings" in src


def test_a_maybe_does_not_end_the_stream():
    """3 Dec: handle_event(self, event) hid the function that notes a near-miss, also called event, so every "maybe"
    raised "'Event' object is not callable" and the speaker's stream ended. Nothing in the handler may call event(...)."""
    import ast
    tree = ast.parse(open(wake.__file__).read())
    handler = next(n for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef) and n.name == "handle_event")
    hidden = {a.arg for a in handler.args.args}
    called = {n.func.id for n in ast.walk(handler) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    assert not (hidden & called)


def test_the_gain_is_off_unless_asked_for(tmp_path):
    from gateway import wake_host
    src = open(wake.__file__).read()
    assert 'os.environ.get("WAKE_GAIN", "0") == "1"' in src
    assert "WAKE_GAIN=" in open(wake_host.__file__).read()


# ── quiet while a voice message is recorded (28 Nov) ────────────────────────

def test_a_recording_in_logos_keeps_its_agents_name_quiet(tmp_path):
    from gateway import wake, wake_host
    env = {"XDG_STATE_HOME": str(tmp_path), "HOME": str(tmp_path)}
    folder = wake_host.state_dir(env)
    folder.mkdir(parents=True, exist_ok=True)
    wake_host.set_quiet("bela", True, env, now=1000)
    path = str(folder / wake_host.QUIET_FILE)
    assert wake.quiet(path, "bela", now=1005) and not wake.quiet(path, "gary", now=1005)
    assert not wake.quiet(path, "bela", now=1000 + wake_host.QUIET_WHILE_S + 1)     # the app stopped saying so
    wake_host.set_quiet("bela", False, env, now=1006)
    assert wake.quiet(path, "bela", now=1008) and not wake.quiet(path, "bela", now=1006 + wake_host.QUIET_AFTER_S + 1)
    assert not wake.quiet(str(tmp_path / "missing.json"), "bela")
    assert wake.QUIET_FILE == wake_host.QUIET_FILE


def test_test_mode_file_and_stretches(tmp_path):
    """Test mode: on only while test.json's time is ahead; sound is cut into stretches, clicks dropped."""
    import json as _json
    from gateway import wake as w
    f = tmp_path / "test.json"
    assert w.test_mode(str(f)) == {}
    f.write_text(_json.dumps({"until": 2000, "gain": True}))
    assert w.test_mode(str(f), now=1999)["gain"] is True
    assert w.test_mode(str(f), now=2001) == {}
    cuts, rate, n = w.Utterances(), 16000, 1024
    quiet, loud = [0.0] * n, [0.1] * n
    out, t = [], 0.0
    plan = [(quiet, -70)] * 10 + [(loud, -20)] * 12 + [(quiet, -70)] * 14 + [(loud, -20)] * 1 + [(quiet, -70)] * 14
    for samples, level in plan:
        got = cuts.feed(samples, rate, t, level, -60.0)
        if got:
            out.append(got)
        t += n / rate
    assert len(out) == 1                                   # the 64 ms click is not a stretch
    assert 0.6 < out[0]["s"] < 0.9 and out[0]["loud"] == -20
    assert sum(len(a) for a in out[0]["audio"]) > 12 * n   # with the lead-in before it


def test_fixed_gain_raises_and_never_clips():
    import array
    from gateway import wake as w
    g = w.Gain(False, fixed=20.0)
    quiet = g(array.array("f", [0.01, -0.01] * 512), 16000, 0.0)
    assert abs(max(quiet) - 0.1) < 1e-3                 # +20 dB
    loud = g(array.array("f", [0.5, -0.5] * 512), 16000, 0.1)
    assert max(loud) <= 0.9 + 1e-6                      # held back: no clipping
    assert w.fixed_db({"WAKE_FIXED_DB": "18"}) == 18.0 and w.fixed_db({}) == 0.0 and w.fixed_db({"WAKE_FIXED_DB": "x"}) == 0.0
    same = w.Gain(False)(array.array("f", [0.01] * 1024), 16000, 0.0)
    assert list(same) == [0.01] * 1024 or abs(same[0] - 0.01) < 1e-9


def test_test_mode_keeps_what_it_heard_in_memory_only(tmp_path):
    """4 Dec: test mode's words are never written to disk; bounded, and forgotten when the test ends or runs out."""
    import json as _json
    log = wake.TestLog(keep=3)
    for i in range(5):
        log.add({"heard": f"words {i}"})
    assert [r["heard"] for r in log.rows()] == ["words 2", "words 3", "words 4"]      # the last few only
    state = tmp_path
    (state / wake.TEST_FILE).write_text(_json.dumps({"until": 2000}))
    assert wake.tidy_test(str(state), log, now=1999) is True and len(log) == 3          # on: kept
    assert wake.tidy_test(str(state), log, now=2001) is False and len(log) == 0         # run out: forgotten
    log.add({"heard": "again"})
    (state / wake.TEST_FILE).unlink()
    assert wake.tidy_test(str(state), log) is False and len(log) == 0                   # switched off: forgotten
    assert not any(p.suffix == ".jsonl" for p in state.iterdir())


def test_wake_server_never_writes_the_words_file():
    src = (REPO / "gateway/wake.py").read_text()
    assert not re.search(r"\btest_log\b", src)                    # the old file handle is gone
    assert not re.search(r"open\([^)]*TEST_LOG", src)
    assert "test_rows.add(row)" in src and "test_rows.clear()" in src
    assert 'start_server(read_rows, "127.0.0.1"' in src                 # read inside the container only


def test_an_old_words_file_is_deleted_at_start(tmp_path):
    (tmp_path / wake.TEST_LOG).write_text('{"heard": "x"}\n')
    assert wake.drop_old_test_log(str(tmp_path)) is True
    assert not (tmp_path / wake.TEST_LOG).exists()
    assert wake.drop_old_test_log(str(tmp_path)) is False
    env = {"HOME": str(tmp_path)}
    folder = wake_host.state_dir(env)
    folder.mkdir(parents=True)
    (folder / wake_host.TEST_WORDS_FILE).write_text('{"heard": "x"}\n')
    assert wake_host.TEST_WORDS_FILE == wake.TEST_LOG
    assert wake_host.drop_test_words(env) is True and not (folder / wake.TEST_LOG).exists()
    assert wake_host.drop_test_words(env) is False


def test_clips_are_kept_only_while_turned_on_and_at_most_twenty(tmp_path):
    """7 Dec: the audio before a detection, kept only while clips.json's time is ahead (a test, then gone)."""
    import json as _json
    import time as _time
    from gateway import wake as w
    pcm = b"\0\0" * 1600
    assert w.keep_clip(str(tmp_path), pcm, 16000, {"heard": "x"}) is None and not (tmp_path / w.CLIPS_DIR).exists()
    (tmp_path / w.CLIPS_FILE).write_text(_json.dumps({"until": _time.time() + 60}))
    for i in range(w.CLIPS_MAX + 3):
        assert w.keep_clip(str(tmp_path), pcm, 16000, {"heard": "alexa turn"}, now=1_796_000_000 + i)
    wavs = sorted((tmp_path / w.CLIPS_DIR).glob("*.wav"))
    assert len(wavs) == w.CLIPS_MAX and all(p.with_suffix(".json").exists() for p in wavs)
    (tmp_path / w.CLIPS_FILE).write_text(_json.dumps({"until": _time.time() - 1}))
    assert w.keep_clip(str(tmp_path), pcm, 16000, {}) is None


# ── a "maybe" wakes at once; the second check runs alongside (7 Dec) ─────────

@pytest.fixture
def wy(monkeypatch):
    """Just enough of the wyoming package (not installed here) for gateway/wake.py's handler."""
    import sys

    class Event:
        def __init__(self, type_, data=None):
            self.type, self.data = type_, dict(data or {})

    def kind(name, *fields):
        class K:
            def __init__(self, **kw):
                for f in fields:
                    setattr(self, f, kw.get(f))

            @staticmethod
            def is_type(t):
                return t == name

            @classmethod
            def from_event(cls, e):
                return cls(**e.data)

            def event(self):
                return Event(name, {f: getattr(self, f) for f in fields})
        return K

    class AsyncEventHandler:
        def __init__(self, *args, **kwargs):
            self.written = []

        async def write_event(self, e):
            self.written.append(e)
    ns = types.SimpleNamespace(
        AudioChunk=kind("audio-chunk", "rate", "width", "channels", "audio"), AudioStart=kind("audio-start", "rate"),
        AudioStop=kind("audio-stop"), Describe=kind("describe"), Ping=kind("ping"), Pong=kind("pong"),
        Detect=kind("detect", "names"), Detection=kind("detection", "name", "timestamp"),
        NotDetected=kind("not-detected"), AsyncEventHandler=AsyncEventHandler)
    mods = {"wyoming": [], "wyoming.audio": ["AudioChunk", "AudioStart", "AudioStop"], "wyoming.info": ["Describe"],
            "wyoming.ping": ["Ping", "Pong"], "wyoming.server": ["AsyncEventHandler"],
            "wyoming.wake": ["Detect", "Detection", "NotDetected"]}
    for name, attrs in mods.items():
        m = types.ModuleType(name)
        for a in attrs:
            setattr(m, a, getattr(ns, a))
        monkeypatch.setitem(sys.modules, name, m)
    return ns


class FakeKWS:
    """A keyword spotter that hears the next of ``hits`` (a phrase id, or "") in each chunk."""

    def __init__(self, hits=()):
        self.hits = list(hits)

    def create_stream(self):
        return types.SimpleNamespace(ready=False, result="")

    def is_ready(self, st):
        return st.ready

    def decode_stream(self, st):
        st.ready, st.result = False, (self.hits.pop(0) if self.hits else "")

    def get_result(self, st):
        return st.result

    def reset_stream(self, st):
        st.result = ""


def _accepting(kws):
    real = kws.create_stream

    def create():
        st = real()
        st.accept_waveform = lambda rate, audio: setattr(st, "ready", True)
        return st
    kws.create_stream = create
    return kws


ALEXA = {"id": "alexa", "phrase": "Alexa", "agent": "household", "threshold": 0.25, "boost": 1.0, "check": True}


def run_handler(wy, tmp_path, monkeypatch, *, first=(), willing=(), heard_words="Alexa", gate=None, chunks=1):
    """Feed ``chunks`` chunks of audio to one wake handler; returns (handler, check calls). ``gate``: an asyncio.Event
    the fake speech-to-text waits for (so a test sees what is sent before the check answers)."""
    calls = []

    async def fake_check(address, pcm, rate, timeout=wake.CHECK_TIMEOUT_S):
        calls.append(len(pcm))
        if gate is not None:
            await gate.wait()
        return heard_words
    monkeypatch.setattr(wake, "check", fake_check)
    spotter = types.SimpleNamespace(refresh=lambda: None, kws=_accepting(FakeKWS(first)),
                                    lenient=_accepting(FakeKWS(willing)), phrases=[dict(ALEXA)],
                                    check_address=("127.0.0.1", 1))
    Handler = wake.make_handler(spotter, str(tmp_path / wake.HEARD_FILE))
    return Handler(), calls


def chunk(wy):
    return wy.AudioChunk(rate=16000, width=2, channels=1, audio=b"\0\0" * 1024).event()


def detections(h, wy):
    return [e for e in h.written if wy.Detection.is_type(e.type)]


async def _settle():
    import asyncio
    for _ in range(20):
        await asyncio.sleep(0)


def test_a_maybe_wakes_at_once_and_the_verdict_follows(wy, tmp_path, monkeypatch):
    import asyncio

    async def go():
        gate = asyncio.Event()
        h, calls = run_handler(wy, tmp_path, monkeypatch, willing=["alexa"], gate=gate)
        await h.handle_event(wy.AudioStart(rate=16000).event())
        await h.handle_event(chunk(wy))
        # sent before speech-to-text was even asked: nothing of the request after the name is held back
        assert len(detections(h, wy)) == 1 and calls == []
        await _settle()
        assert calls == [2048]                                                  # the check runs alongside
        row = json.loads((tmp_path / wake.HEARD_FILE).read_text())["heard"][-1]
        assert row["how"] == "unconfirmed" and row["agent"] == "household" and row["wake"].endswith("-alexa")
        assert not (tmp_path / wake.CONFIRM_FILE).exists()
        gate.set()
        await _settle()
        verdict = json.loads((tmp_path / wake.CONFIRM_FILE).read_text())["verdicts"][-1]
        assert verdict["wake"] == row["wake"] and verdict["confirmed"] is True and verdict["answered"] is True
        assert "Alexa" not in json.dumps(verdict)                             # never the words
        kinds = [e["kind"] for e in json.loads((tmp_path / wake.EVENTS_FILE).read_text())["events"]]
        assert kinds == ["recheck"]
        await h.handle_event(wy.AudioStop().event())
        assert not [e for e in h.written if wy.NotDetected.is_type(e.type)]
    asyncio.run(go())


def test_not_the_name_is_noted_as_a_maybe_after_the_wake(wy, tmp_path, monkeypatch):
    import asyncio

    async def go():
        h, _ = run_handler(wy, tmp_path, monkeypatch, willing=["alexa"], heard_words="Sun on the balcony")
        await h.handle_event(wy.AudioStart(rate=16000).event())
        await h.handle_event(chunk(wy))
        await _settle()
        assert len(detections(h, wy)) == 1
        verdict = json.loads((tmp_path / wake.CONFIRM_FILE).read_text())["verdicts"][-1]
        assert verdict["confirmed"] is False and verdict["answered"] is True
        events = json.loads((tmp_path / wake.EVENTS_FILE).read_text())["events"]
        assert [(e["kind"], e["answered"]) for e in events] == [("maybe", True)]
    asyncio.run(go())


def test_no_answer_from_speech_to_text_is_no_verdict(wy, tmp_path, monkeypatch):
    import asyncio

    async def go():
        h, _ = run_handler(wy, tmp_path, monkeypatch, willing=["alexa"], heard_words=None)
        await h.handle_event(wy.AudioStart(rate=16000).event())
        await h.handle_event(chunk(wy))
        await _settle()
        verdict = json.loads((tmp_path / wake.CONFIRM_FILE).read_text())["verdicts"][-1]
        assert verdict["confirmed"] is None and verdict["answered"] is False
    asyncio.run(go())


def test_the_first_spotter_still_wakes_with_no_second_check(wy, tmp_path, monkeypatch):
    import asyncio

    async def go():
        h, calls = run_handler(wy, tmp_path, monkeypatch, first=["alexa"], willing=["alexa"])
        await h.handle_event(wy.AudioStart(rate=16000).event())
        await h.handle_event(chunk(wy))
        await _settle()
        assert len(detections(h, wy)) == 1 and calls == []
        row = json.loads((tmp_path / wake.HEARD_FILE).read_text())["heard"][-1]
        assert row["how"] == "spotter" and "wake" not in row and not (tmp_path / wake.CONFIRM_FILE).exists()
        assert [e["kind"] for e in json.loads((tmp_path / wake.EVENTS_FILE).read_text())["events"]] == ["detect"]
    asyncio.run(go())


def test_test_mode_and_quiet_still_wake_nothing(wy, tmp_path, monkeypatch):
    import asyncio
    import time as _time

    async def go(prepare):
        for f in (wake.TEST_FILE, wake.QUIET_FILE, wake.HEARD_FILE):
            (tmp_path / f).unlink(missing_ok=True)
        prepare()
        h, calls = run_handler(wy, tmp_path, monkeypatch, willing=["alexa"])
        await h.handle_event(wy.AudioStart(rate=16000).event())
        await h.handle_event(chunk(wy))
        await _settle()
        return h, calls
    h, calls = asyncio.run(go(lambda: (tmp_path / wake.TEST_FILE).write_text(json.dumps({"until": _time.time() + 60}))))
    assert detections(h, wy) == [] and calls == [] and h.hits and h.hits[0][2] == "willing"
    h, calls = asyncio.run(go(lambda: (tmp_path / wake.QUIET_FILE).write_text(
        json.dumps({"agents": {"household": _time.time() + 60}}))))
    assert detections(h, wy) == [] and calls == [] and not (tmp_path / wake.HEARD_FILE).exists()


def test_the_dashboard_reads_the_verdict(heard):
    import asyncio
    import time as _time
    env, _ = heard
    folder = wake_host.state_dir(env)
    assert wake_host.CONFIRM_FILE == wake.CONFIRM_FILE and wake_host.UNCONFIRMED == "unconfirmed"
    assert wake_host.verdict("w1", env) is None
    assert asyncio.run(wake_host.wait_verdict("w1", 0.05, env)) is None             # none in time: answered
    wake.note_verdict(str(folder / wake.CONFIRM_FILE), {"wake": "w1", "confirmed": False})
    wake.note_verdict(str(folder / wake.CONFIRM_FILE), {"wake": "w2", "confirmed": True})
    wake.note_verdict(str(folder / wake.CONFIRM_FILE), {"wake": "w3", "confirmed": None})
    assert asyncio.run(wake_host.wait_verdict("w1", 0.05, env)) is False
    assert asyncio.run(wake_host.wait_verdict("w2", 0.05, env)) is True
    assert asyncio.run(wake_host.wait_verdict("w3", 0.05, env)) is None
    old = _time.time() - wake.HEARD_S - 1
    wake.note_verdict(str(folder / wake.CONFIRM_FILE), {"wake": "w4", "confirmed": True}, now=old)
    wake.note_verdict(str(folder / wake.CONFIRM_FILE), {"wake": "w5", "confirmed": True})
    assert wake_host.verdict("w4", env) is None


def test_a_stop_word_heard_on_a_maybe_stops_a_timer_only_once_confirmed(heard):
    import time as _time
    env, write = heard
    folder = wake_host.state_dir(env)
    now = _time.time()
    write({"agent": "household", "id": "okay_stop", "phrase": "Okay stop", "how": "unconfirmed", "wake": "s1", "at": now})
    assert not wake_host.stop_heard(now - 1, env)                                     # no verdict yet: wait
    wake.note_verdict(str(folder / wake.CONFIRM_FILE), {"wake": "s1", "confirmed": True})
    assert wake_host.stop_heard(now - 1, env) and not wake_host.stop_heard(now - 1, env)
    write({"agent": "household", "id": "okay_stop", "phrase": "Okay stop", "how": "unconfirmed", "wake": "s2",
           "at": now + 1})
    wake.note_verdict(str(folder / wake.CONFIRM_FILE), {"wake": "s2", "confirmed": False})
    assert not wake_host.stop_heard(now - 1, env)                                     # not the phrase: never


def _converse(heard, monkeypatch, tmp_path, verdict, text="what is on tonight"):
    """One request after an unconfirmed wake, with ``verdict`` (True, False, None: none at all) for it."""
    import time as _time
    from aiohttp import web
    from gateway import request_record as rr
    from gateway import voice_converse as vc
    from tests.unit.test_voice_converse import FakeClient, FakeLinks, _post, ev
    env, write = heard
    monkeypatch.setenv("HOME", env["HOME"])
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.delenv("XDG_STATE_HOME", raising=False)
    monkeypatch.delenv("LOGOS_VOICE_AGENT", raising=False)
    monkeypatch.setattr(wake_host, "CONFIRM_WAIT_S", 0.1)
    links = FakeLinks(FakeClient([ev("run_completed", "Ten past four.")]))
    records = rr.Records(None)

    def app():
        a = web.Application()
        a["agent_links"] = links
        vc.register(a)
        a[rr.KEY] = records
        return a
    write({"agent": "gary", "phrase": "Alexa", "id": "alexa", "how": "unconfirmed", "wake": "w9", "at": _time.time()})
    if verdict is not None:
        wake.note_verdict(str(wake_host.state_dir(env) / wake.CONFIRM_FILE), {"wake": "w9", "confirmed": verdict})
    status, out = _post(app, {"Authorization": f"Bearer {vc.token()}"},
                        {"text": text, "device_id": "pe1", "conversation_id": "c1"})
    assert status == 200
    return out, links, records


def test_not_the_name_is_answered_with_silence_and_the_agent_never_asked(heard, monkeypatch, tmp_path):
    from gateway import request_record as rr
    out, links, records = _converse(heard, monkeypatch, tmp_path, False)
    assert out["speech"] == "" and out["continue"] is False and links.asked == [] and links._client.started == []
    rec = records.rows[-1]
    assert rec["outcome"] == "not_for_me" and rec["reason"] == rr.NOT_THE_NAME and rec["handled_by"] == "nobody"
    assert "agent" not in [s["stage"] for s in rec["path"]]
    assert "false wake" in rr.detail(rec, "Home")


def test_a_confirmed_wake_or_none_in_time_is_answered(heard, monkeypatch, tmp_path):
    from gateway import tts
    for verdict in (True, None):
        wake_host.forget()
        out, links, _ = _converse(heard, monkeypatch, tmp_path, verdict)
        assert tts.unmark(out["speech"])[0] == "Ten past four." and links.asked == ["gary"], verdict


def test_nothing_heard_after_not_the_name_is_no_false_wake_for_the_tuning(heard, monkeypatch, tmp_path):
    from gateway.stt import NOTHING_HEARD
    out, links, _ = _converse(heard, monkeypatch, tmp_path, False, text=NOTHING_HEARD)
    assert out["speech"] == "" and links.asked == []
    assert not (wake_host.state_dir(heard[0]) / "signals.json").exists()


# ── gap-free start: the audio around a wake, to speech-to-text (8 Dec) ──────

def test_the_ring_keeps_the_last_seconds_in_memory():
    ring = wake.Ring(seconds=1.0, rate=100)               # 200 bytes
    for i in range(30):
        ring.add(bytes([i]) * 20)                         # 10 samples a chunk
    assert 200 <= len(ring) < 220
    assert ring.last(0.2, rate=100) == bytes([28]) * 20 + bytes([29]) * 20
    assert ring.last(5.0, rate=100)[-20:] == bytes([29]) * 20 and len(ring.last(5.0, rate=100)) == len(ring)
    ring.add(b"")
    ring.clear()
    assert len(ring) == 0 and ring.last(1.0, rate=100) == b""
    assert wake.fill_key({"WAKE_FILL_KEY": " k "}) == "k" and wake.fill_key({}) == ""


def _pcm(n, value):
    return int(value).to_bytes(2, "little", signed=True) * n


def fill_handler(wy, tmp_path, monkeypatch, *, first=(), willing=(), key="k1", tests=None):
    """A wake handler with the gap-free start's key; what it sends to speech-to-text is kept in ``sent``."""
    import time as _time
    sent = []

    async def fake_push(address, k, row, pcm, timeout=2.0):
        sent.append((k, dict(row), pcm))
        return True
    if key:
        monkeypatch.setenv("WAKE_FILL_KEY", key)
    else:
        monkeypatch.delenv("WAKE_FILL_KEY", raising=False)
    monkeypatch.setattr(wake, "push_fill", fake_push)
    if tests is not None:
        (tmp_path / wake.TESTS_FILE).write_text(json.dumps({"on": tests}))
    wake._tests.update(at=-1e9, state=None)
    h, _ = run_handler(wy, tmp_path, monkeypatch, first=first, willing=willing)
    return h, sent


def audio_chunk(wy, value, n=1600):
    return wy.AudioChunk(rate=16000, width=2, channels=1, audio=_pcm(n, value)).event()


def test_a_wake_sends_the_seconds_before_it_and_what_follows_until_the_stream_stops(wy, tmp_path, monkeypatch):
    import asyncio

    async def go():
        h, sent = fill_handler(wy, tmp_path, monkeypatch, first=["", "", "", "alexa"])
        await h.handle_event(wy.AudioStart(rate=16000).event())
        for v in range(1, 5):                                  # 0.1 s each; the 4th wakes it
            await h.handle_event(audio_chunk(wy, v))
        assert len(detections(h, wy)) == 1 and sent == []      # the Detection is never held up for this
        for v in (5, 6):                                       # still arriving after the Detection
            await h.handle_event(audio_chunk(wy, v))
        await h.handle_event(wy.AudioStop().event())
        await _settle()
        return sent, h
    sent, h = asyncio.run(go())
    assert len(sent) == 1
    key, row, pcm = sent[0]
    assert key == "k1" and row == {"at": row["at"], "phrase": "Alexa", "rate": 16000, "detected": 4 * 1600}
    assert row["detected"] == 4 * 1600                         # the chunk that woke it is in what came before
    assert pcm == b"".join(_pcm(1600, v) for v in range(1, 7))
    assert len(h.ring) == 0 and h.fill is None                 # nothing held once the stream stopped


def test_long_before_is_cut_to_three_seconds_and_a_hang_up_sends_it(wy, tmp_path, monkeypatch):
    import asyncio

    async def go():
        h, sent = fill_handler(wy, tmp_path, monkeypatch, first=[""] * 49 + ["alexa"])
        await h.handle_event(wy.AudioStart(rate=16000).event())
        for v in range(50):                                    # 5 s
            await h.handle_event(audio_chunk(wy, v))
        await h.disconnect()                                   # Home Assistant hangs up on reading the Detection
        await _settle()
        return sent
    (_, row, pcm), = asyncio.run(go())
    assert len(pcm) == int(wake.FILL_BEFORE_S * 16000) * 2 and row["detected"] == len(pcm) // 2
    assert pcm[-2:] == _pcm(1, 49) and pcm[:2] == _pcm(1, 20)


def test_with_no_stop_it_goes_after_a_moment_and_after_audio_is_capped(wy, tmp_path, monkeypatch):
    import asyncio
    monkeypatch.setattr(wake, "FILL_WAIT_S", 0.05)

    async def go():
        h, sent = fill_handler(wy, tmp_path, monkeypatch, first=["alexa"])
        await h.handle_event(wy.AudioStart(rate=16000).event())
        for v in range(1, 20):                                 # 1.8 s after the wake
            await h.handle_event(audio_chunk(wy, v))
        await asyncio.sleep(0.1)
        return sent
    (_, row, pcm), = asyncio.run(go())
    assert row["detected"] == 1600 and len(pcm) == 1600 * 2 + int(wake.FILL_AFTER_S * 16000) * 2


def test_a_maybe_sends_it_too(wy, tmp_path, monkeypatch):
    import asyncio

    async def go():
        h, sent = fill_handler(wy, tmp_path, monkeypatch, willing=["alexa"])
        await h.handle_event(wy.AudioStart(rate=16000).event())
        await h.handle_event(audio_chunk(wy, 3))
        await h.handle_event(wy.AudioStop().event())
        await _settle()
        return sent
    (_, row, pcm), = asyncio.run(go())
    assert row["detected"] == 1600 and pcm == _pcm(1600, 3)      # woken on a "maybe": the check decides, as before


def test_switched_off_without_a_key_or_in_test_mode_nothing_is_kept_or_sent(wy, tmp_path, monkeypatch):
    import asyncio
    import time as _time

    async def go(**kw):
        h, sent = fill_handler(wy, tmp_path, monkeypatch, first=["", "alexa"], **kw)
        await h.handle_event(wy.AudioStart(rate=16000).event())
        await h.handle_event(audio_chunk(wy, 1))
        ring = len(h.ring)
        await h.handle_event(audio_chunk(wy, 2))
        await h.handle_event(wy.AudioStop().event())
        await _settle()
        return h, sent, ring
    h, sent, ring = asyncio.run(go(tests={"gap_free_start": False}))
    assert len(detections(h, wy)) == 1 and sent == [] and ring == 0          # the wake itself as before
    (tmp_path / wake.TESTS_FILE).unlink()
    h, sent, ring = asyncio.run(go(key=""))
    assert len(detections(h, wy)) == 1 and sent == [] and ring == 0
    (tmp_path / wake.TEST_FILE).write_text(json.dumps({"until": _time.time() + 60}))
    h, sent, _ = asyncio.run(go())
    assert detections(h, wy) == [] and sent == []


def test_the_audio_is_never_written_to_disk(wy, tmp_path, monkeypatch):
    import asyncio

    async def go():
        h, sent = fill_handler(wy, tmp_path, monkeypatch, first=["", "alexa"])
        await h.handle_event(wy.AudioStart(rate=16000).event())
        for v in (1111, 2222, 3333):
            await h.handle_event(audio_chunk(wy, v))
        await h.handle_event(wy.AudioStop().event())
        await _settle()
        return sent
    assert asyncio.run(go())
    files = [p for p in tmp_path.rglob("*") if p.is_file()]
    assert {p.name for p in files} <= {wake.HEARD_FILE, wake.EVENTS_FILE}
    for p in files:
        assert _pcm(4, 2222) not in p.read_bytes()


def test_the_wake_container_gets_the_same_key_as_speech_to_text(tmp_path):
    from gateway import stt_host
    env = env_for(tmp_path, "TTS_BIND=192.0.2.20\nWAKE_PORT=10400\nSTT_PORT=10300\n")
    defs = {"gary": {"speaker_name": "Juno"}}
    rt = Runtime(defs)
    assert wake_host.WakeHost(rt, env, probe=lambda a: True, user="1000:1000").up() is True
    run = " ".join(next(a for a in rt.argvs if a[:2] == ["docker", "run"]))
    key = stt_host.fill_key(env)
    assert f"WAKE_FILL_KEY={key}" in run and len(key) == 32 and key not in stt_host.token(env)
    rt2 = Runtime(defs)
    stt_host.SttHost(rt2, env, probe=lambda a: True).up()
    assert f"STT_FILL_KEY={key}" in " ".join(next(a for a in rt2.argvs if a[:2] == ["docker", "run"]))
    # Without speech-to-text there is nowhere to send it: no key either.
    rt3 = Runtime(defs)
    wake_host.WakeHost(rt3, env_for(tmp_path, "TTS_BIND=192.0.2.20\nWAKE_PORT=10400\n"), probe=lambda a: True,
                       user="1000:1000").up()
    assert "WAKE_FILL_KEY" not in " ".join(next(a for a in rt3.argvs if a[:2] == ["docker", "run"]))
