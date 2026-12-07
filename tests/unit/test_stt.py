"""The house speaker's speech-to-text container (Voice VO.1): its memory, its two doors, how it is run."""
import asyncio
import json
import stat
import threading
import types
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from gateway import stt, stt_host
from gateway import voiceprint as vp


def test_heard_keeps_embeddings_by_the_hash_of_the_words_for_half_an_hour():
    h = stt.Heard()
    h.add("What's on today?", [0.1, 0.2], {"speech": 1.8, "snr": 20, "clipped": False}, now=1000)
    h.add("Add milk", [0.3, 0.4], {"speech": 1.2}, now=1010)
    rows = h.find(vp.heard_key("whats on TODAY"), now=1020)
    assert len(rows) == 1 and rows[0]["embedding"] == [0.1, 0.2] and rows[0]["speech"] == 1.8
    assert "key" not in rows[0] and "text" not in rows[0]                    # neither the words nor their hash go out
    assert [r["embedding"] for r in h.find(now=1020)] == [[0.3, 0.4], [0.1, 0.2]]   # newest first
    assert h.find(vp.heard_key("What's on today?"), now=1000 + stt.KEEP_S + 1) == []
    for i in range(stt.MAX_HEARD + 5):
        h.add(f"n {i}", None, {}, now=1030)
    assert len(h.find(now=1030)) == stt.MAX_HEARD


def test_the_words_are_not_kept_anywhere():
    h = stt.Heard()
    h.add("the secret is swordfish", [0.5], {}, now=1)
    assert "swordfish" not in json.dumps(h._rows)


def test_authorised():
    assert stt.authorised("k", "Bearer k")
    assert not stt.authorised("k", "Bearer x") and not stt.authorised("", "Bearer ") and not stt.authorised("k", "k")


def test_to_float_mixes_down_and_resamples():
    import numpy as np
    pcm = np.array([1000, -1000] * 4800, dtype="<i2").tobytes()     # 0.1 s of stereo at 48 kHz
    a = stt.to_float(pcm, 48000, 2, 2)
    assert len(a) == 1600 and abs(float(a.max())) < 1e-6              # the two channels cancel out
    mono = stt.to_float(np.full(16000, 16384, dtype="<i2").tobytes(), 16000, 2, 1)
    assert len(mono) == 16000 and abs(float(mono[0]) - 0.5) < 1e-6
    with pytest.raises(ValueError):
        stt.to_float(b"\0" * 10, 16000, 1, 1)


@pytest.fixture
def door():
    heard = stt.Heard()
    heard.add("Lights off", [0.1, 0.9], {"speech": 1.5, "snr": 18, "clipped": False})
    got = []

    def recording(path, note=False):
        got.append(open(path, "rb").read())
        return {"quality": {"speech": 9.0, "snr": 22, "clipped": False}, "embedding": [1.0],
                "pieces": [[0.7]] if note else [[1.0], [0.5]]}

    server = ThreadingHTTPServer(("127.0.0.1", 0), stt.make_http("tok", heard, recording, lambda: [[0.2]]))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}", got
    server.shutdown()


def call(url, token="tok", data=None):
    req = urllib.request.Request(url, data=data, method="POST" if data is not None else "GET",
                                 headers={"Authorization": f"Bearer {token}"} if token else {})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, None


def test_the_dashboards_door_needs_its_token(door):
    base, got = door
    assert call(base + "/health", token="")[0] == 200
    assert call(base + "/heard", token="")[0] == 401 and call(base + "/heard", token="nope")[0] == 401
    assert call(base + "/embed", token="nope", data=b"x")[0] == 401
    assert got == []


def test_the_dashboard_asks_for_what_was_heard_the_cohort_and_a_recording(door):
    base, got = door
    status, d = call(base + "/heard?key=" + vp.heard_key("lights off"))
    assert status == 200 and d["heard"][0]["embedding"] == [0.1, 0.9]
    assert call(base + "/heard?key=" + vp.heard_key("lights on"))[1]["heard"] == []
    assert call(base + "/cohort")[1] == {"cohort": [[0.2]]}
    status, d = call(base + "/embed", data=b"RIFF....")
    assert status == 200 and d["pieces"] == [[1.0], [0.5]] and got == [b"RIFF...."]
    assert call(base + "/embed", data=b"")[0] == 400
    assert call(base + "/other")[0] == 404


def test_a_voice_note_is_asked_for_as_a_note(door):
    """5 Dec: /embed?note=1 is a voice note (more of it heard, fewer pieces: Ears.from_recording)."""
    base, got = door
    status, d = call(base + "/embed?note=1", data=b"OggS....")
    assert status == 200 and d["pieces"] == [[0.7]] and d["embedding"] == [1.0] and got == [b"OggS...."]
    assert call(base + "/embed?note=1", token="nope", data=b"x")[0] == 401


# ── how it is run (gateway/stt_host.py) ─────────────────────────────────────────────────────

def env_for(tmp_path, text=None):
    if text is not None:
        (tmp_path / ".config" / "logos").mkdir(parents=True, exist_ok=True)
        (tmp_path / ".config" / "logos" / "speaker").write_text(text)
    return {"HOME": str(tmp_path)}


def test_off_unless_the_speaker_file_names_a_port(tmp_path):
    assert stt_host.settings(env_for(tmp_path)) is None
    assert stt_host.settings(env_for(tmp_path, "TTS_BIND=192.0.2.20\n")) is None
    assert stt_host.settings(env_for(tmp_path, "TTS_BIND=192.0.2.20\nSTT_PORT=10300\n")) == {
        "bind": "192.0.2.20", "port": 10300, "trim": None, "end": None, "limit": 0.0}     # None: the speaker tests (7 Dec)
    with pytest.raises(stt_host.SttError):
        stt_host.settings(env_for(tmp_path, "TTS_BIND=192.0.2.20\nSTT_PORT=10200\n"))     # the speaker voices' port
    with pytest.raises(stt_host.SttError):
        stt_host.settings(env_for(tmp_path, "TTS_BIND=192.0.2.20\nSTT_PORT=lots\n"))


def test_the_token_is_made_once_and_private(tmp_path):
    env = env_for(tmp_path)
    t = stt_host.token(env)
    assert len(t) > 30 and stt_host.token(env) == t
    assert stat.S_IMODE((tmp_path / ".config/logos/stt.token").stat().st_mode) == 0o600


class Runner:
    def run(self, argv, **kw):
        return types.SimpleNamespace(returncode=0)

    def sleep(self, s):
        pass


class Runtime:
    def __init__(self):
        self.runner, self.argvs = Runner(), []

    def run(self, argv, check=True, input=None):
        self.argvs.append(argv)
        return ""


def test_up_puts_wyoming_on_the_lan_and_the_dashboards_door_on_loopback(tmp_path):
    rt = Runtime()
    env = env_for(tmp_path, "TTS_BIND=192.0.2.20\nSTT_PORT=10300\n")
    probed = []
    assert stt_host.SttHost(rt, env, probe=lambda a: probed.append(a) or True).up() is True
    run = " ".join(next(a for a in rt.argvs if a[:2] == ["docker", "run"]))
    for part in ("--read-only", "--cap-drop ALL", "no-new-privileges", "--dns 127.0.0.1", "--user 10000:10000",
                 "-p 192.0.2.20:10300:10300", f"-p 127.0.0.1:{stt_host.HTTP_PORT}:{stt_host.HTTP_PORT}",
                 "stt.py:/app/stt.py:ro", "voiceprint.py:/app/voiceprint.py:ro", "--memory 2g", "logos-stt:2"):
        assert part in run, part
    assert f"STT_TOKEN={stt_host.token(env)}" in run and "STT_TRIM" not in run   # not set: the speaker test's switch (7 Dec)
    assert f"192.0.2.20:{stt_host.HTTP_PORT}" not in run                     # the token's door is never on the LAN
    assert probed == [("192.0.2.20", 10300)]


def test_up_does_nothing_when_off(tmp_path):
    rt = Runtime()
    assert stt_host.SttHost(rt, env_for(tmp_path, "TTS_BIND=192.0.2.20\n")).up() is None
    assert rt.argvs == []


def test_the_image_pins_what_it_fetches():
    text = (stt_host.BUILD_DIR / "Dockerfile").read_text()
    for pin in ("SPEAKER_MODEL_SHA256=", "LIBRISPEECH_SHA256=", "WORDS_MODEL_SHA256=", "python@sha256:", "sherpa-onnx==",
                "wyoming=="):
        assert pin in text
    assert "USER 10000:10000" in text


def test_the_speaker_like_reference_voices():
    import numpy as np
    rng = np.random.default_rng(0)
    clean = rng.standard_normal(3 * vp.RATE).astype(np.float32) * 0.1
    a, b = stt.speaker_like(clean, seed=4), stt.speaker_like(clean, seed=4)
    assert np.array_equal(a, b) and len(a) == len(clean) and float(np.abs(a).max()) <= 0.7 + 1e-6   # the same every start
    spec = np.abs(np.fft.rfft(a - stt.speaker_like(np.zeros_like(clean), seed=4)))
    f = np.fft.rfftfreq(len(a), 1 / vp.RATE)
    assert spec[f > 6000].mean() < spec[(f > 500) & (f < 3000)].mean() / 5         # band-limited like the speaker
    assert len(stt.command_pieces(np.zeros(6 * vp.RATE))) == 2 and stt.command_pieces(np.zeros(vp.RATE)) == []


def test_the_cohort_door_takes_a_channel():
    asked = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), stt.make_http("tok", stt.Heard(), lambda p: {},
                                                                 lambda channel="phone": asked.append(channel) or [[0.1]]))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        assert call(base + "/cohort?channel=speaker") == (200, {"cohort": [[0.1]]}) and asked == ["speaker"]
        assert call(base + "/cohort?channel=nope")[0] == 400
    finally:
        server.shutdown()


# ── Dropping what came after the request (6 Dec) ─────────────────────────────────────────────

def sound(seconds, db, seed=0):
    """Something like speech: noise that swells four times a second (syllables), its loud parts near ``db`` dBFS."""
    import numpy as np
    n = int(seconds * vp.RATE)
    t = np.arange(n) / vp.RATE
    wave = np.random.default_rng(seed).standard_normal(n) * (0.55 + 0.45 * np.sin(2 * np.pi * 4 * t))
    return (wave * 10 ** (db / 20)).astype(np.float32)


def room(seconds, db=-55, seed=9):
    import numpy as np
    return (np.random.default_rng(seed).standard_normal(int(seconds * vp.RATE)) * 10 ** (db / 20)).astype(np.float32)


def take(*parts):
    import numpy as np
    return np.concatenate(parts)


def kept_s(audio, unlike=None):
    keep, why = stt.find_trim(audio, unlike)
    return round(keep / vp.RATE, 1), why


def test_a_quieter_tail_after_a_pause_is_dropped():
    audio = take(sound(2.0, -12), room(0.8), sound(6.0, -32, seed=1))          # the request, a pause, a TV 20 dB down
    assert kept_s(audio) == (2.3, "quieter")                                    # the request and 0.3 s of the pause
    assert stt.listening(audio, *stt.find_trim(audio)) == {"listened": 8.8, "stopped": "pause", "trimmed": 6.5, "why": "quieter"}


def test_a_tv_murmuring_on_under_the_request_still_leaves_a_pause():
    import numpy as np
    tv = sound(9.0, -38, seed=1)                                                # never silent, 26 dB under the person
    audio = tv + np.concatenate([sound(2.0, -12), np.zeros(7 * vp.RATE, dtype=np.float32)])
    assert kept_s(audio) == (2.3, "quieter")
    nearer = sound(9.0, -27, seed=1) + np.concatenate([sound(2.0, -12), np.zeros(7 * vp.RATE, dtype=np.float32)])
    assert kept_s(nearer) == (9.0, "")                                          # 15 dB under: no real gap, all kept


def test_a_tv_straight_after_the_request_with_no_silence_between():
    audio = take(sound(2.0, -12), sound(6.0, -38, seed=1))                      # the level drops and stays down:
    assert kept_s(audio) == (2.3, "quieter")                                    # that is the pause


def test_the_person_pausing_and_going_on_is_kept_whole():
    audio = take(sound(1.5, -12), room(0.9), sound(2.0, -14, seed=1), room(0.4))
    assert kept_s(audio) == (round(len(audio) / vp.RATE, 1), "")
    one_word = take(sound(1.5, -12), room(0.9), sound(0.25, -15, seed=1), room(1.2))     # "... off", then the wait
    assert kept_s(one_word) == (round(len(one_word) / vp.RATE, 1), "")
    softer = take(sound(1.5, -12), room(0.9), sound(3.0, -22, seed=1), room(0.4))        # 10 dB softer: still them
    assert kept_s(softer) == (round(len(softer) / vp.RATE, 1), "")
    last_word = take(sound(2.0, -12), room(0.7), sound(0.4, -30, seed=1), room(1.0))     # a soft last word, then
    assert kept_s(last_word) == (4.1, "")                                                # Home Assistant's wait


def test_the_pause_after_the_person_went_on_is_the_one_cut_at():
    audio = take(sound(1.5, -12), room(0.9), sound(2.0, -12, seed=1), room(0.8), sound(5.0, -35, seed=2))
    assert kept_s(audio) == (4.7, "quieter")


def test_without_a_pause_everything_is_kept():
    assert kept_s(take(sound(8.0, -12))) == (8.0, "")
    assert kept_s(take(sound(2.0, -12), room(0.4), sound(6.0, -12, seed=1))) == (8.4, "")   # a gap, too short
    assert kept_s(take(room(3.0), room(3.0, seed=3))) == (6.0, "")              # nothing but the room: nothing to compare
    assert kept_s(take(sound(0.2, -12), room(1.0), sound(5.0, -35, seed=1))) == (6.2, "")   # a click is not a request
    assert kept_s(take(sound(2.0, -12), room(1.4))) == (3.4, "")                # only Home Assistant's own wait after it
    assert stt.find_trim(room(0.0)) == (0, "")


def test_quiet_audio_is_left_alone():
    audio = take(sound(2.0, -48), room(0.8, -90), sound(6.0, -70, seed=1))      # too quiet to trust the measure
    assert kept_s(audio) == (8.8, "")


def test_another_voice_counts_only_with_a_tail_that_is_also_quieter():
    audio = take(sound(3.0, -12), room(0.8), sound(6.0, -18, seed=1))           # 6 dB down: not clearly quieter
    asked = []

    def unlike(score):
        return lambda a, b: asked.append((len(a) / vp.RATE, len(b) / vp.RATE)) or score

    assert kept_s(audio) == (9.8, "")                                           # by loudness alone: kept
    assert kept_s(audio, unlike(0.02)) == (3.3, "other_voice")
    assert asked == [(3.0, 4.0)]                                                # the request against the start of the rest
    assert kept_s(audio, unlike(0.3)) == (9.8, "") and kept_s(audio, unlike(None)) == (9.8, "")
    assert kept_s(audio, unlike(stt.TRIM_VOICE_UNLIKE)) == (9.8, "")
    as_loud = take(sound(3.0, -12), room(0.8), sound(6.0, -12, seed=1))
    asked.clear()
    assert kept_s(as_loud, unlike(0.0)) == (9.8, "") and asked == []            # as loud as the request: never asked
    pauses = take(sound(3.0, -12), *[part for k in range(4) for part in (room(0.8), sound(2.5, -18, seed=k))])
    assert kept_s(pauses, unlike(0.5))[1] == "" and len(asked) == stt.TRIM_VOICE_TRIES   # a TV full of pauses: two looks
    asked.clear()
    short = take(sound(1.0, -12), room(0.8), sound(6.0, -18, seed=1))           # too little of the request to tell
    assert kept_s(short, unlike(0.0)) == (7.8, "") and asked == []


def test_audio_that_ran_to_the_limit_says_so():
    audio = take(sound(2.0, -12), room(0.8), sound(12.2, -32, seed=1))
    keep, why = stt.find_trim(audio)
    assert stt.listening(audio, keep, why) == {"listened": 15.0, "stopped": "limit", "trimmed": 12.7, "why": "quieter"}
    assert stt.listening(audio[:int(14.4 * vp.RATE)], keep, why)["stopped"] == "pause"
    whole = stt.listening(audio, len(audio), "")
    assert whole == {"listened": 15.0, "stopped": "limit", "trimmed": 0.0}      # nothing dropped: no why


class DeafEars(stt.Ears):
    """The models left out: the words are how long the audio was, the embedding its length."""

    def transcribe(self, audio):
        return f"{len(audio) / vp.RATE:.1f}"

    def embed(self, audio):
        return [float(len(audio))]


def pcm_of(audio):
    import numpy as np
    return (np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes()


def test_the_words_and_the_voice_are_made_from_the_request_alone():
    audio = take(sound(2.0, -12), room(0.8), sound(6.0, -32, seed=1))
    text, emb, q = DeafEars("", "", "").hear(pcm_of(audio), vp.RATE, 2, 1)
    assert text == "2.3" and q["listened"] == 8.8 and q["stopped"] == "pause" and q["trimmed"] == 6.5 and q["why"] == "quieter"
    assert 1.5 <= q["speech"] <= 2.4 and emb and emb[0] < 2.5 * vp.RATE         # the TV is in neither
    h = stt.Heard()
    h.add(text, emb, q, now=10)
    row = h.find(now=11)[0]                                                    # as the dashboard gets it (GET /heard)
    assert (row["listened"], row["stopped"], row["trimmed"], row["why"]) == (8.8, "pause", 6.5, "quieter")


def test_switched_off_everything_is_kept_and_the_listening_is_still_recorded():
    audio = take(sound(2.0, -12), room(0.8), sound(6.0, -32, seed=1))
    text, _, q = DeafEars("", "", "", trim=False).hear(pcm_of(audio), vp.RATE, 2, 1)
    assert text == "8.8" and q["listened"] == 8.8 and q["stopped"] == "pause" and q["trimmed"] == 0.0 and "why" not in q


def test_a_fault_while_looking_for_the_pause_keeps_everything(monkeypatch):
    def broken(audio, unlike=None):
        raise RuntimeError("no")
    monkeypatch.setattr(stt, "find_trim", broken)
    audio = take(sound(2.0, -12), room(0.8), sound(6.0, -32, seed=1))
    text, _, q = DeafEars("", "", "").hear(pcm_of(audio), vp.RATE, 2, 1)
    assert text == "8.8" and q["trimmed"] == 0.0


def test_the_switch_is_in_the_speaker_file_and_on_by_default(tmp_path):
    assert stt_host.settings(env_for(tmp_path, "TTS_BIND=192.0.2.20\nSTT_PORT=10300\nSTT_TRIM=0\n"))["trim"] is False
    assert stt_host.settings(env_for(tmp_path, "TTS_BIND=192.0.2.20\nSTT_PORT=10300\nSTT_TRIM=1\n"))["trim"] is True
    rt = Runtime()
    env = env_for(tmp_path, "TTS_BIND=192.0.2.20\nSTT_PORT=10300\nSTT_TRIM=0\n")
    assert stt_host.SttHost(rt, env, probe=lambda a: True).up() is True
    assert "STT_TRIM=0" in " ".join(next(a for a in rt.argvs if a[:2] == ["docker", "run"]))


# ── Ending the turn here (7 Dec) ─────────────────────────────────────────────────────────────

def test_the_switches_are_in_the_speaker_file_and_off_by_default(tmp_path):
    base = "TTS_BIND=192.0.2.20\nSTT_PORT=10300\n"
    conf = stt_host.settings(env_for(tmp_path, base + "STT_END=1\nSTT_LISTEN_MAX_S=10\n"))
    assert conf["end"] is True and conf["limit"] == 10.0
    for odd in ("2", "15", "soon", ""):                                          # outside 3 to 14 s: no limit
        assert stt_host.settings(env_for(tmp_path, base + f"STT_LISTEN_MAX_S={odd}\n"))["limit"] == 0.0
    assert stt_host.settings(env_for(tmp_path, base + "STT_END=yes\n"))["end"] is False     # only "1" is on
    rt = Runtime()
    assert stt_host.SttHost(rt, env_for(tmp_path, base), probe=lambda a: True).up() is True
    run = " ".join(next(a for a in rt.argvs if a[:2] == ["docker", "run"]))
    assert "STT_END" not in run and "STT_LISTEN_MAX_S=0" in run        # not set: the speaker test's switch (7 Dec)
    rt = Runtime()
    stt_host.SttHost(rt, env_for(tmp_path, base + "STT_END=1\nSTT_LISTEN_MAX_S=8\n"), probe=lambda a: True).up()
    run = " ".join(next(a for a in rt.argvs if a[:2] == ["docker", "run"]))
    assert "STT_END=1" in run and "STT_LISTEN_MAX_S=8" in run
    assert stt.Ears("", "", "").ending() is False and stt.Ears("", "", "").limit_s == 0.0
    assert stt.Ears("", "", "", limit_s=2.0).limit_s == 0.0 and stt.Ears("", "", "", limit_s=9.0).limit_s == 9.0


def feed(turn, audio, chunk_s=0.03):
    """The audio in the small pieces Home Assistant sends: [(seconds in when found, seconds of request)]."""
    pcm, step, found = pcm_of(audio), int(chunk_s * vp.RATE) * 2, []
    for i in range(0, len(pcm), step):
        upto = turn.add(pcm[i:i + step])
        if upto:
            found.append((round(min(i + step, len(pcm)) / 2 / vp.RATE, 1), round(upto / vp.RATE, 1)))
    return found


def test_a_pause_is_found_as_the_audio_arrives():
    audio = take(sound(2.0, -12), room(0.8), sound(6.0, -32, seed=1))            # the request, a pause, a TV
    assert feed(stt.Turn(tries=1), audio) == [(2.4, 2.3)]                        # 0.4 s into the pause; 0.3 s of it kept
    assert feed(stt.Turn(), audio)[0] == (2.4, 2.3)                              # (the TV's own gaps are pauses too)
    assert feed(stt.Turn(), take(sound(8.0, -12))) == []                         # no pause: nothing to ask about
    assert feed(stt.Turn(), take(room(3.0), room(3.0, seed=3))) == []            # only the room
    assert feed(stt.Turn(), take(sound(0.2, -12), room(1.0), sound(3.0, -35, seed=1))) == []    # a click
    assert feed(stt.Turn(), take(sound(2.0, -12), room(0.3), sound(2.0, -12, seed=1))) == []    # a gap inside a sentence
    many = take(*[part for k in range(6) for part in (sound(1.5, -12, seed=k), room(0.6))])
    assert len(feed(stt.Turn(), many)) == stt.END_TRIES                          # a few times a turn at most
    assert feed(stt.Turn(tries=0), audio) == []                                  # only a limit: never asked
    odd = stt.Turn()
    assert [odd.add(pcm_of(audio)[i:i + 333]) for i in range(0, 80000, 333)].count(None) < 241   # any chunk size
    assert feed(stt.Turn(tries=1), audio, chunk_s=1.0) == [(3.0, 2.3)]           # found in one big piece too


def test_the_same_pauses_whether_the_audio_is_whole_or_arriving():
    import numpy as np
    audio = take(sound(1.5, -12), room(0.9), sound(2.0, -12, seed=1), room(0.8), sound(5.0, -35, seed=2))
    whole = stt.Pauses(stt.END_PAUSE_S)
    at = [i for i, level in enumerate(stt.frame_levels(audio).tolist()) if whole.step(level)]
    assert [(round((i + 1) * 0.02, 1)) for i in at] == [1.9, 4.8]
    assert [found for found, _ in feed(stt.Turn(), np.asarray(audio))] == [1.9, 4.8]


def test_the_listening_limit():
    turn = stt.Turn(limit_s=3.0)
    pcm = pcm_of(sound(4.0, -12))
    assert turn.add(pcm[:int(2.9 * vp.RATE) * 2]) is None and not turn.over()
    turn.add(pcm[int(2.9 * vp.RATE) * 2:])
    assert turn.over() and turn.seconds == 4.0
    none = stt.Turn()
    none.add(pcm)
    assert not none.over()                                                       # no limit: Home Assistant's own


def test_ended_at_a_whole_request_only_that_is_heard():
    audio = take(sound(2.0, -12), room(0.8), sound(1.0, -14, seed=1))            # the TV as loud as the person
    upto = int(2.3 * vp.RATE)
    text, emb, q = DeafEars("", "", "").hear(pcm_of(audio), vp.RATE, 2, 1, False, "complete", upto)
    assert text == "2.3" and q == {**q, "listened": 3.8, "stopped": "complete", "trimmed": 1.5} and "why" not in q
    assert emb[0] <= upto
    text, _, q = DeafEars("", "", "").hear(pcm_of(audio), vp.RATE, 2, 1, False, "complete", 10 ** 9)
    assert text == "3.8" and q["trimmed"] == 0.0                                 # a length it never had: all kept
    text, _, q = DeafEars("", "", "").hear(pcm_of(audio), vp.RATE, 2, 1, False, "limit", 0)
    assert text == "3.8" and q["stopped"] == "limit"                             # at the limit: the usual trim, if any
    assert DeafEars("", "", "").hear(pcm_of(audio), vp.RATE, 2, 1)[2]["stopped"] == "pause"


@pytest.fixture
def wyoming(monkeypatch):
    """Stand-ins for the wyoming package (in the image, not in the test environment): just enough for
    stt.make_handler. What the handler writes is kept in ``written``."""
    import sys

    class Event:
        def __init__(self, type, data=None, payload=None):
            self.type, self.data, self.payload = type, data or {}, payload

    def kind(name, *fields):
        class Kind:
            def __init__(self, *a, **kw):
                for k in fields:
                    setattr(self, k, None)
                for k, v in list(zip(fields, a)) + list(kw.items()):
                    setattr(self, k, v)

            def event(self):
                data = {k: getattr(self, k) for k in fields if k != "audio"}
                return Event(name, data, getattr(self, "audio", None))

            @staticmethod
            def is_type(t):
                return t == name

            @staticmethod
            def from_event(e):
                return Kind(**e.data, **({"audio": e.payload} if "audio" in fields else {}))
        return Kind

    class Handler:
        def __init__(self, *a, **kw):
            self.written = []

        async def write_event(self, event):
            self.written.append((event.type, dict(event.data)))

    mods = {
        "wyoming": types.ModuleType("wyoming"),
        "wyoming.asr": types.SimpleNamespace(Transcribe=kind("transcribe", "name", "language"),
                                             Transcript=kind("transcript", "text", "language")),
        "wyoming.audio": types.SimpleNamespace(AudioStart=kind("audio-start", "rate", "width", "channels"),
                                               AudioChunk=kind("audio-chunk", "rate", "width", "channels", "audio"),
                                               AudioStop=kind("audio-stop")),
        "wyoming.event": types.SimpleNamespace(Event=Event),
        "wyoming.info": types.SimpleNamespace(Describe=kind("describe"), Info=kind("info", "asr"),
                                              **{n: (lambda **kw: kw) for n in ("AsrModel", "AsrProgram", "Attribution")}),
        "wyoming.ping": types.SimpleNamespace(Ping=kind("ping"), Pong=kind("pong")),
        "wyoming.server": types.SimpleNamespace(AsyncEventHandler=Handler),
    }
    for name, mod in mods.items():
        monkeypatch.setitem(sys.modules, name, mod)
    return types.SimpleNamespace(Event=Event, **vars(mods["wyoming.asr"]), **vars(mods["wyoming.audio"]))


class ScriptEars(DeafEars):
    """Says what it was told to for each length of audio (to 0.1 s); the length for any other."""

    def __init__(self, script, **kw):
        super().__init__("", "", "", **kw)
        self.script, self.made = script, []

    def transcribe(self, audio):
        s = round(len(audio) / vp.RATE, 1)
        self.made.append(s)
        return self.script.get(s, f"{s}")


def speak(wy, ears, audio, client, reads=True, heard=None):
    """One turn through the real handler. ``client(text) -> bool`` plays the Home Assistant side: asked with each
    ``logos-heard``, True ends the turn as the integration does. Returns (what was written, seconds sent)."""
    async def run():
        h = stt.make_handler(ears, heard or stt.Heard())()
        await h.handle_event(wy.Transcribe(language="en").event())
        if reads:
            await h.handle_event(wy.Event(stt.STREAM_EVENT))
        await h.handle_event(wy.AudioStart(rate=vp.RATE, width=2, channels=1).event())
        pcm, step, sent, seen = pcm_of(audio), 960, 0, 0
        for i in range(0, len(pcm), step):
            await h.handle_event(wy.AudioChunk(rate=vp.RATE, width=2, channels=1, audio=pcm[i:i + step]).event())
            sent = min(i + step, len(pcm))
            if h.asking is not None and not h.asking.done():
                await asyncio.wait([h.asking])                               # the words so far are made meanwhile
            new, seen = h.written[seen:], len(h.written)
            stop = [d for t, d in new if t == stt.STOP_EVENT]
            done = [d for t, d in new if t == stt.HEARD_EVENT and client(d["text"])]
            if done:
                await h.handle_event(wy.Event(stt.END_EVENT, {"why": "complete", "samples": done[0]["samples"]}))
            if done or stop:
                break
        assert await h.handle_event(wy.AudioStop().event()) is False
        return h.written, round(sent / 2 / vp.RATE, 1)
    return asyncio.run(run())


LIGHTS = "Turn off the kitchen lights."
REQUEST_THEN_TV = lambda: take(sound(2.0, -12), room(0.8), sound(9.0, -32, seed=1))     # noqa: E731


def test_a_whole_request_ends_the_turn_and_the_tv_after_it_is_never_sent(wyoming):
    ears, heard = ScriptEars({2.3: LIGHTS}, end=True), stt.Heard()
    written, sent = speak(wyoming, ears, REQUEST_THEN_TV(), lambda text: text == LIGHTS, heard=heard)
    assert written == [(stt.HEARD_EVENT, {"text": LIGHTS, "samples": int(2.3 * vp.RATE)}),
                       ("transcript", {"text": LIGHTS, "language": "en"})]
    assert sent <= 2.6                                                       # 11.8 s were coming: the TV never arrived
    row = heard.find()[0]
    assert row["stopped"] == "complete" and row["listened"] == sent and row["trimmed"] == round(sent - 2.3, 1)
    assert "why" not in row


def test_an_unfinished_request_is_listened_to_until_home_assistant_stops(wyoming):
    audio = take(sound(1.2, -12), room(0.7), sound(1.5, -12, seed=1), room(1.2))     # "Set a timer … for ten minutes."
    ears, heard, asked = ScriptEars({1.5: "Set a timer", 3.7: "Set a timer for ten minutes."}, end=True), stt.Heard(), []
    written, sent = speak(wyoming, ears, audio, lambda text: asked.append(text) or text.endswith("minutes."), heard=heard)
    assert asked == ["Set a timer", "Set a timer for ten minutes."]          # each pause asked; only the second is whole
    assert [t for t, _ in written] == [stt.HEARD_EVENT, stt.HEARD_EVENT, "transcript"]
    assert written[-1][1]["text"] == "Set a timer for ten minutes." and heard.find()[0]["stopped"] == "complete"
    # Never whole (it is for the agent): every bit is sent, and the turn ends as it always has.
    ears, heard = ScriptEars({}, end=True), stt.Heard()
    written, sent = speak(wyoming, ears, audio, lambda text: False, heard=heard)
    assert sent == 4.6 and written[-1] == ("transcript", {"text": "4.6", "language": "en"})
    assert heard.find()[0]["stopped"] == "pause" and heard.find()[0]["trimmed"] == 0.0


def test_switched_off_or_with_home_assistants_own_client_nothing_new_is_sent(wyoming):
    for ears, reads in ((ScriptEars({}), True),                      # STT_END not set, a client that reads
                        (ScriptEars({}, end=True), False),           # switched on, Home Assistant's own Wyoming client
                        (ScriptEars({}), False)):
        heard = stt.Heard()
        written, sent = speak(wyoming, ears, REQUEST_THEN_TV(), lambda text: True, reads=reads, heard=heard)
        assert written == [("transcript", {"text": "2.3", "language": "en"})]    # the words alone, the TV trimmed
        assert sent == 11.8 and ears.made == [2.3]                               # all of it sent; made once, at the end
        assert heard.find()[0]["stopped"] == "pause" and heard.find()[0]["why"] == "quieter"


def test_a_length_the_server_never_sent_does_not_cut_the_audio(wyoming):
    async def run():
        ears, heard = ScriptEars({}, end=True), stt.Heard()
        h = stt.make_handler(ears, heard)()
        await h.handle_event(wyoming.Event(stt.STREAM_EVENT))
        await h.handle_event(wyoming.AudioStart(rate=vp.RATE, width=2, channels=1).event())
        await h.handle_event(wyoming.AudioChunk(rate=vp.RATE, width=2, channels=1,
                                                audio=pcm_of(take(sound(2.0, -12), room(0.2)))).event())
        await h.handle_event(wyoming.Event(stt.END_EVENT, {"why": "complete", "samples": 1600}))
        await h.handle_event(wyoming.AudioStop().event())
        return h.written, heard.find()[0]
    written, row = asyncio.run(run())
    assert written == [("transcript", {"text": "2.2", "language": "en"})] and row["stopped"] == "pause"


def test_the_listening_limit_tells_the_client_to_stop(wyoming):
    ears, heard = ScriptEars({}, limit_s=4.0), stt.Heard()                   # a limit alone: the words are never asked
    written, sent = speak(wyoming, ears, take(sound(9.0, -12)), lambda text: True, heard=heard)
    assert written == [(stt.STOP_EVENT, {"why": "limit"}), ("transcript", {"text": "4.0", "language": "en"})]
    assert sent == 4.0 and heard.find()[0]["stopped"] == "limit" and ears.made == [4.0]


def test_the_wake_words_second_check_is_never_ended_here(wyoming):
    async def run():
        ears = ScriptEars({}, end=True, limit_s=3.0)
        h = stt.make_handler(ears, stt.Heard())()
        await h.handle_event(wyoming.Transcribe(name=stt.CHECK_NAME).event())
        await h.handle_event(wyoming.Event(stt.STREAM_EVENT))
        await h.handle_event(wyoming.AudioStart(rate=vp.RATE, width=2, channels=1).event())
        await h.handle_event(wyoming.AudioChunk(rate=vp.RATE, width=2, channels=1,
                                                audio=pcm_of(take(sound(2.0, -12), room(2.0)))).event())
        await h.handle_event(wyoming.AudioStop().event())
        return h.written
    assert asyncio.run(run()) == [("transcript", {"text": "4.0", "language": None})]


def test_the_whole_way_with_the_dashboards_answer(wyoming, tmp_path, monkeypatch):
    """The handler here, and Logos's own yes or no (gateway/voice_complete.py) as the client's answer."""
    from gateway import timers_api, voice_complete, wake_host
    from tests.unit.test_fast_home import FakeLinks, fast
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.delenv("LOGOS_VOICE_AGENT", raising=False)
    env_for(tmp_path, "TTS_BIND=192.0.2.20\nSTT_PORT=10300\nSTT_END=1\n")
    wake_host.forget()
    f, svc = fast(tmp_path)
    app = {"agent_links": FakeLinks(), "fast_home": f,
           "timers": timers_api.Timers({"HOME": str(tmp_path)}, path=tmp_path / "timers.json")}

    def whole(text):
        return voice_complete.enabled() and asyncio.run(voice_complete.whole(app, text))

    def client(text):                                    # speak() runs its own loop: ask from a thread, as HTTP would
        out = []
        t = threading.Thread(target=lambda: out.append(whole(text)))
        t.start()
        t.join()
        return out[0]
    audio = take(sound(1.2, -12), room(0.7), sound(1.5, -12, seed=1), room(0.8), sound(8.0, -32, seed=2))
    ears = ScriptEars({1.5: "Turn off the", 3.7: LIGHTS}, end=True)
    written, sent = speak(wyoming, ears, audio, client)
    assert [d.get("text") for _, d in written] == ["Turn off the", LIGHTS, LIGHTS] and sent <= 4.0
    assert svc.ha.http.calls == []                       # asked twice, and no light was switched by the asking
    ears = ScriptEars({1.5: "What's the weather", 3.7: "What's the weather like tomorrow?"}, end=True)
    written, sent = speak(wyoming, ears, audio, client)  # for the agent: never whole, Home Assistant decides
    assert sent == 12.2 and written[-1][0] == "transcript"
