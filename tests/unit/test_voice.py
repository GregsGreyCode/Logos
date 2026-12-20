"""gateway/voice.py: the HTTP side of the voice service, with the model replaced by a stand-in."""
import http.client
import json
import sys
import threading
import types
from http.server import ThreadingHTTPServer

import numpy as np

import pytest

from gateway import voice, voice_host

TOKENS = {"gary": "tok-gary", "bela": "tok-bela"}


def form(fields, file=None, boundary="XbOuNdArY"):
    parts = []
    for k, v in fields.items():
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    if file:
        name, data = file
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n'
                     f'Content-Type: application/octet-stream\r\n\r\n'.encode() + data + b"\r\n")
    return f"multipart/form-data; boundary={boundary}", b"".join(parts) + f"--{boundary}--\r\n".encode()


def test_parse_form_keeps_binary_audio_intact():
    audio = bytes(range(256)) * 4 + b"\r\n--not-the-boundary\r\n"
    ctype, body = form({"model": "whisper-1", "language": "fr"}, ("note.ogg", audio))
    fields, upload = voice.parse_form(ctype, body)
    assert fields == {"model": "whisper-1", "language": "fr"}
    assert upload == ("note.ogg", audio)
    with pytest.raises(voice.BadRequest):
        voice.parse_form("application/json", b"{}")


def test_agent_for_needs_an_exact_bearer_token():
    assert voice.agent_for(TOKENS, "Bearer tok-bela") == "bela"
    assert voice.agent_for(TOKENS, "bearer tok-gary") == "gary"
    for bad in ("", "Bearer", "Bearer nope", "Basic tok-gary", "tok-gary"):
        assert voice.agent_for(TOKENS, bad) is None
    assert voice.agent_for({"x": ""}, "Bearer ") is None


@pytest.fixture
def server():
    seen = []

    def transcribe(path, language):
        with open(path, "rb") as f:
            data = f.read()
        if data == b"broken":
            raise EOFError("not audio")
        seen.append((path, language, data))
        return {"text": "bonjour tout le monde", "language": language or "fr", "duration": 2.5}

    srv = ThreadingHTTPServer(("127.0.0.1", 0), voice.make_handler(TOKENS, transcribe))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv.server_address[1], seen
    srv.shutdown()


def call(port, method="POST", path=voice.PATH, token="tok-gary", fields=None, file=("note.ogg", b"OggS-audio")):
    ctype, body = form(fields or {}, file)
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    headers = {"Content-Type": ctype}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    conn.request(method, path, body=body if method == "POST" else None, headers=headers)
    r = conn.getresponse()
    return r.status, r.read().decode()


def test_a_recording_comes_back_as_text_and_the_file_is_removed(server):
    import os
    port, seen = server
    status, body = call(port, fields={"model": "whisper-1", "language": "fr"})
    assert status == 200
    assert json.loads(body) == {"text": "bonjour tout le monde", "language": "fr", "duration": 2.5}
    path, language, data = seen[0]
    assert (language, data) == ("fr", b"OggS-audio") and path.endswith(".ogg")
    assert not os.path.exists(path)
    status, body = call(port, fields={"response_format": "text"})
    assert (status, body) == (200, "bonjour tout le monde\n")


def test_refusals(server):
    port, seen = server
    assert call(port, token=None)[0] == 401
    assert call(port, token="someone-else")[0] == 401
    assert call(port, path="/v1/models")[0] == 404
    assert call(port, file=None)[0] == 400
    assert call(port, file=("note.ogg", b"broken"))[0] == 422
    assert call(port, method="GET", path="/health")[0] == 200
    assert seen == []


def test_host_config_lists_only_tokens():
    assert voice_host.build_config({"gary": "a", "bela": "b"}) == {"agents": {"bela": "b", "gary": "a"}}
    assert voice_host.uses_voice({"voice": True}) and not voice_host.uses_voice({})


# ── Parakeet, loudness and long recordings (4 Dec) ───────────────────────────────────────────

R = voice.RATE


def test_chunks_gather_spans_up_to_the_limit_and_end_in_a_pause():
    s = lambda a, b: (int(a * R), int(b * R))  # noqa: E731
    spans = [s(0, 10), s(11, 20), s(21, 27), s(28, 40), s(41, 42)]
    got = [(a / R, b / R) for a, b in voice.chunks(spans, max_s=28)]
    assert got == [(0, 27), (28, 42)]                      # every piece ends where a span ends
    assert all(b - a <= 28 for a, b in got)
    assert voice.chunks([]) == [] and voice.chunks([(5, 5)]) == []


def test_a_span_longer_than_the_limit_is_cut_into_equal_parts():
    got = voice.chunks([(0, 70 * R)], max_s=28)
    assert len(got) == 3 and got[0][0] == 0 and got[-1][1] == 70 * R
    assert all(b - a <= 28 * R for a, b in got)
    assert all(a == b for (_, a), (b, _) in zip(got, got[1:]))   # nothing lost between them


def tone(db, seconds=2.0):
    t = np.arange(int(seconds * R)) / R
    return (np.sin(2 * np.pi * 220 * t) * np.sqrt(2) * 10 ** (db / 20)).astype(np.float32)   # RMS = db


def test_quiet_speech_is_lifted_to_the_target():
    gain = voice.loudness_gain_db(tone(-32))
    assert gain == pytest.approx(12.0, abs=0.2)
    lifted, g = voice.normalise(tone(-32))
    assert g == gain
    assert 20 * np.log10(np.sqrt(np.mean(lifted ** 2))) == pytest.approx(voice.TARGET_DB, abs=0.3)


def test_loud_enough_silence_and_hiss_are_left_alone_and_the_gain_is_capped():
    assert voice.loudness_gain_db(tone(-21)) == 0.0                  # already near the target
    assert voice.loudness_gain_db(np.zeros(R, np.float32)) == 0.0     # silence
    assert voice.loudness_gain_db(tone(-70)) == 0.0                   # too quiet to be speech
    assert voice.loudness_gain_db(tone(-55)) == voice.MAX_GAIN_DB     # +20 dB at most
    assert voice.loudness_gain_db(np.zeros(10, np.float32)) == 0.0    # shorter than a frame
    assert voice.normalise(tone(-25))[0].dtype == np.float32
    same, g = voice.normalise(tone(-10))
    assert g == 0.0 and np.array_equal(same, tone(-10))


def test_the_gain_never_makes_the_peaks_clip():
    a = tone(-40)
    a[::400] = 0.5                                                    # 0.25 % of the samples: the 99.9th percentile is 0.5
    assert voice.loudness_gain_db(a) == pytest.approx(voice.PEAK_DB - 20 * np.log10(0.5), abs=0.1)   # not the +12 dB the level asks for


def test_the_speech_level_ignores_the_pauses():
    speech_with_pauses = np.concatenate([tone(-32, 0.5), np.zeros(R * 3, np.float32), tone(-32, 0.5)])
    assert voice.loudness_gain_db(speech_with_pauses) == pytest.approx(12.0, abs=0.3)


def test_language_is_guessed_from_little_words():
    assert voice.guess_language("Can you please add milk to the list for me") == "en"
    assert voice.guess_language("Est-ce que tu peux ajouter du lait sur la liste pour moi") == "fr"
    assert voice.guess_language("Okay") == "auto" and voice.guess_language("") == "auto"


def test_any_format_is_decoded_to_16k_mono(monkeypatch):
    made = []

    class Frame:
        def __init__(self, n):
            self.n = n

        def to_ndarray(self):
            return np.full((1, self.n), 16384, dtype=np.int16)

    class Resampler:
        def __init__(self, **kw):
            made.append(kw)

        def resample(self, frame):
            return [Frame(frame)] if frame else [Frame(10)]

    class Container:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def decode(self, audio):
            return iter([480, 480])

    opened = []
    monkeypatch.setitem(sys.modules, "av", types.SimpleNamespace(
        open=lambda p: opened.append(p) or Container(), AudioResampler=Resampler))
    for name in ("note.webm", "note.ogg", "note.m4a", "note.wav"):
        a = voice.decode(name)
        assert a.dtype == np.float32 and len(a) == 970 and float(a[0]) == 0.5
    assert opened == ["note.webm", "note.ogg", "note.m4a", "note.wav"]
    assert made[0] == {"format": "s16", "layout": "mono", "rate": 16000}


class FakeRec:
    def __init__(self, texts):
        self.texts, self.heard = list(texts), []

    def create_stream(self):
        rec = self

        class Stream:
            result = types.SimpleNamespace(text="")

            def accept_waveform(self, rate, audio):
                rec.heard.append((rate, len(audio)))
                self.result = types.SimpleNamespace(text=rec.texts.pop(0))
        return Stream()

    def decode_stream(self, st):
        pass


def parakeet(monkeypatch, texts, spans, seconds=60.0, **kw):
    monkeypatch.setattr(voice, "decode", lambda path: tone(-35, seconds))
    monkeypatch.setattr(voice, "speech_spans", lambda audio: spans)
    t = voice.Transcriber("/none", idle_s=0, **kw)
    rec = FakeRec(texts)
    monkeypatch.setattr(t, "_load_parakeet", lambda: rec)
    return t, rec


def test_parakeet_hears_a_long_note_in_pieces_and_joins_them(monkeypatch):
    spans = [(0, 20 * R), (21 * R, 40 * R), (41 * R, 59 * R)]
    t, rec = parakeet(monkeypatch, ["Hello there.", " ", "See you tomorrow."], spans)
    got = t.transcribe("long.webm")
    assert got["text"] == "Hello there. See you tomorrow."
    assert got["language"] == "en" and got["duration"] == 60.0 and got["engine"] == "parakeet"
    assert got["gain_db"] == pytest.approx(15.0, abs=0.3)               # the quiet note was lifted
    assert [n for _, n in rec.heard] == [21 * R, 20 * R, 19 * R]        # half a second of quiet either side
    assert {r for r, _ in rec.heard} == {16000}


def test_parakeet_reports_the_language_it_was_told_or_guesses(monkeypatch):
    t, _ = parakeet(monkeypatch, ["je suis dans le train et je rentre pour le dîner"] * 2, [(0, R)])
    assert t.transcribe("a.m4a")["language"] == "fr"
    assert t.transcribe("a.m4a", "en")["language"] == "en"


def test_silence_gives_no_words(monkeypatch):
    t, rec = parakeet(monkeypatch, [], [])
    assert t.transcribe("a.ogg")["text"] == "" and rec.heard == []


def test_whisper_takes_over_when_parakeet_will_not_load(monkeypatch, capsys):
    loads = []

    class Model:
        def __init__(self, *a, **kw):
            loads.append(1)

        def transcribe(self, audio, **kw):
            assert isinstance(audio, np.ndarray)                     # the decoded, lifted audio, not the file
            return [types.SimpleNamespace(text=" hello ")], types.SimpleNamespace(language="en", duration=1.0)

    monkeypatch.setitem(sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=Model))
    monkeypatch.setattr(voice, "decode", lambda path: tone(-20, 1.0))
    t = voice.Transcriber("/none", idle_s=0, parakeet_path="/no/such/model")

    def broken():
        raise RuntimeError("no model files")
    monkeypatch.setattr(t, "_load_parakeet", broken)
    got = t.transcribe("a.ogg")
    assert (got["text"], got["engine"], got["language"]) == ("hello", "whisper", "en")
    assert "parakeet would not load (RuntimeError); using whisper instead" in capsys.readouterr().out
    assert t.transcribe("a.ogg")["engine"] == "whisper" and len(loads) == 1   # Whisper is not loaded again


def test_the_engine_switch():
    assert voice.Transcriber(idle_s=0).engine == "parakeet"
    assert voice.Transcriber(idle_s=0, engine="whisper").engine == "whisper"
    assert voice.Transcriber(idle_s=0, engine="nonsense").engine == "parakeet"


def test_a_dropped_model_gives_its_memory_back(monkeypatch):
    """19 Dec: the model was dropped but its memory stayed with the process, 600 MB more each time."""
    seen = []
    t = voice.Transcriber("/none", idle_s=0)
    t._model, t._loaded, t._last, t.idle_s = object(), "parakeet", -1e9, 1

    class Stop(Exception):
        pass

    naps = iter([None])

    def sleep(_):
        try:
            next(naps)
        except StopIteration:
            raise Stop

    monkeypatch.setattr(voice.time, "sleep", sleep)
    monkeypatch.setattr(voice, "give_back_memory", lambda: seen.append(t._model))
    with pytest.raises(Stop):
        t._reap()
    assert seen == [None]                    # once, and only after the model was let go


def test_giving_memory_back_is_harmless_without_glibc(monkeypatch):
    def missing(name):
        raise OSError(name)

    monkeypatch.setattr(voice.ctypes, "CDLL", missing)
    voice.give_back_memory()


def test_the_log_has_engine_and_gain_and_the_reply_keeps_its_shape(capsys):
    def transcribe(path, language):
        return {"text": "secret words", "language": "en", "duration": 3.0, "engine": "parakeet", "gain_db": 12.5}

    srv = ThreadingHTTPServer(("127.0.0.1", 0), voice.make_handler(TOKENS, transcribe))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        status, body = call(srv.server_address[1])
    finally:
        srv.shutdown()
    assert status == 200 and json.loads(body) == {"text": "secret words", "language": "en", "duration": 3.0}
    out = capsys.readouterr().out
    assert "gary: 3.0 s of en in" in out and "(parakeet, +12.5 dB)" in out and "secret" not in out


def test_the_image_is_rebuilt_and_takes_parakeet_from_the_speaker_image():
    from gateway import stt_host
    assert voice_host.IMAGE == "logos-voice:3" and voice_host.STT_IMAGE == stt_host.IMAGE

    class Runner:
        def __init__(self, have):
            self.have = have

        def run(self, cmd):
            return types.SimpleNamespace(returncode=0 if cmd[-1] in self.have else 1)

    for have, args in (({stt_host.IMAGE}, ["--build-arg", f"WORDS_FROM={stt_host.IMAGE}"]), (set(), [])):
        ran = []
        rt = types.SimpleNamespace(runner=Runner(have), run=lambda cmd, ran=ran, **kw: ran.append(cmd))
        assert voice_host.VoiceHost(rt).ensure_image() is True
        assert ran == [["docker", "build", "-q", "-t", "logos-voice:3", *args, str(voice_host.BUILD_DIR)]]
    pin = "269c3819b33395c9a85b68afa6378d76cb52ccb2f38cb9e657285c23e0a1ebe8"       # the encoder
    dockerfile = (voice_host.BUILD_DIR / "Dockerfile").read_text()
    assert "ARG WORDS_FROM=words-fetched" in dockerfile and "FROM ${WORDS_FROM} AS words" in dockerfile
    assert pin in dockerfile and pin in (stt_host.BUILD_DIR / "Dockerfile").read_text()   # the same files
