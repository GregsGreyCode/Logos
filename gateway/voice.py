"""Speech-to-text for every agent: one small HTTP server in front of one speech model (F31).

An agent sends a voice note and gets its words back. The endpoint has the shape of
OpenAI's ``POST /v1/audio/transcriptions``, which hermes already knows how to call
(``stt.provider: openai`` with a ``base_url``), so the agent image needs nothing added.

- Each agent has its own token; a request without a known token is refused.
- The audio is written to a temporary file, transcribed and deleted. Neither the audio
  nor the text is kept or logged: the log line has the agent, the durations, the language,
  the engine and the gain the recording was lifted by.
- The model (4 Dec): NVIDIA Parakeet TDT 0.6B v3, the house speaker's model, which heard phone voice
  notes better than Whisper small. Quiet recordings are brought up to a speaking level first, and long
  ones are cut at their pauses into pieces of 28 s at most (:class:`Transcriber`). Whisper small stays
  as the fallback (``VOICE_ENGINE=whisper``, or when Parakeet will not load).
- One recording at a time. The model is loaded on first use and dropped after a quiet
  spell, so an idle service costs almost no memory.
- Settings › Household words (gateway/household_words.py): the transcript is put right with what
  speech-to-text mishears (whole words); Whisper is also given the words as ``hotwords``. The dashboard
  writes the list into this container's volume (``words.json``); it is read again within a few
  seconds of a change, without a restart. With it come the names Logos knows automatically (people,
  agents, birthdays, places in the calendars): a near miss of one is put right too
  (household_words.fix_names), and Whisper is told them after the words.

Runs in the ``logos-voice`` container (infra/voice/Dockerfile). Stdlib only apart from numpy, PyAV,
sherpa-onnx and faster-whisper, which are imported when the first recording arrives, so the HTTP side
can be tested without them.
"""
from __future__ import annotations

import ctypes
import json
import os
import sys
import tempfile
import threading
import time
from email.parser import BytesParser
from email.policy import HTTP
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

try:                                     # mounted beside this file in the container
    import household_words as hw         # type: ignore
except ImportError:
    try:                                 # the gateway's tests
        from gateway import household_words as hw
    except ImportError:                  # a container made before it was mounted: no words until `up`
        hw = None                        # type: ignore

MAX_UPLOAD = 100 * 1024 * 1024          # long dictation (23 Nov: 30 minutes at 32 kbit/s is about 7 MB; room for the rest)
PATH = "/v1/audio/transcriptions"


class BadRequest(Exception):
    pass


def parse_form(content_type: str, body: bytes) -> Tuple[Dict[str, str], Optional[Tuple[str, bytes]]]:
    """Split a multipart form into its text fields and its one uploaded file ``(filename, bytes)``."""
    if "multipart/form-data" not in (content_type or ""):
        raise BadRequest("expected multipart/form-data")
    message = BytesParser(policy=HTTP).parsebytes(
        b"Content-Type: " + content_type.encode() + b"\r\nMIME-Version: 1.0\r\n\r\n" + body)
    fields: Dict[str, str] = {}
    upload = None
    for part in message.iter_parts():
        name = part.get_param("name", header="content-disposition")
        data = part.get_payload(decode=True) or b""
        if name == "file":
            upload = (part.get_filename() or "audio", data)
        elif name:
            fields[str(name)] = data.decode("utf-8", "replace").strip()
    return fields, upload


def agent_for(tokens: Mapping[str, str], authorization: str) -> Optional[str]:
    """The agent a bearer token belongs to. ``tokens`` is ``{agent: token}``."""
    scheme, _, given = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not given.strip():
        return None
    return next((name for name, token in tokens.items() if token and token == given.strip()), None)


def quiet_onnxruntime() -> None:
    """faster-whisper uses onnxruntime to find speech in a recording, and recent onnxruntime
    builds collect usage telemetry. Switch it off. The container also has no working DNS
    (gateway/voice_host.py), so nothing could be sent by name anyway."""
    try:
        import onnxruntime
        onnxruntime.disable_telemetry_events()
    except Exception:
        pass


RATE = 16000                            # what both models listen at: 16 kHz mono
MAX_SECONDS = 2 * 3600                  # a recording is read up to two hours (the web chat records 30 minutes)
CHUNK_S = 28.0                          # Parakeet hears one piece at a time; pieces end in a pause, 28 s at most
                                        # (it was trained on pieces up to about 30 s)

# Loudness (4 Dec: the household admin speaks softly and the phone recordings are quiet). The speech
# is brought up to TARGET_DB (RMS of its loud part) before anything listens to it, by at most
# MAX_GAIN_DB and never so far that its peaks clip. Already loud enough, or nothing but silence and
# hiss: left as it is.
TARGET_DB = -20.0
MAX_GAIN_DB = 20.0
MIN_GAIN_DB = 3.0                       # less than this is not worth changing the audio for
SILENCE_DB = -60.0                      # quieter than this is not speech, however soft
PEAK_DB = -1.0
FRAME = RATE // 50                      # 20 ms


def _db(x: float) -> float:
    import math
    return 20.0 * math.log10(max(float(x), 1e-10))


def loudness_gain_db(audio) -> float:
    """How many dB to lift ``audio`` (16 kHz mono floats, -1..1) by: 0.0 when it should be left alone.

    The speech level is the RMS of the loudest tenth of its 20 ms frames (the pauses between words do
    not pull it down), the peak is the 99.9th percentile of the samples (one click does not hold the
    rest back)."""
    import numpy as np
    a = np.asarray(audio, dtype=np.float32)
    n = len(a) // FRAME
    if n == 0:
        return 0.0
    frames = a[:n * FRAME].reshape(n, FRAME)
    rms = np.sqrt(np.mean(frames.astype(np.float64) ** 2, axis=1))
    loud = np.sort(rms)[-max(1, n // 10):]
    level = _db(float(np.sqrt(np.mean(loud ** 2))))
    if level < SILENCE_DB:
        return 0.0
    peak = _db(float(np.percentile(np.abs(a), 99.9)))
    gain = min(TARGET_DB - level, MAX_GAIN_DB, PEAK_DB - peak)
    return round(gain, 1) if gain >= MIN_GAIN_DB else 0.0


def normalise(audio) -> Tuple[Any, float]:
    """``(audio, gain in dB)``: :func:`loudness_gain_db` applied (and the odd louder sample held at full scale)."""
    import numpy as np
    gain = loudness_gain_db(audio)
    if not gain:
        return audio, 0.0
    return np.clip(np.asarray(audio, dtype=np.float32) * (10 ** (gain / 20.0)), -1.0, 1.0), gain


def decode(path: str, max_s: float = MAX_SECONDS):
    """Any recording a phone or browser makes (WebM/Opus, Ogg, MP4/M4A/AAC, WAV, FLAC, MP3) as 16 kHz
    mono floats (PyAV, which carries ffmpeg's decoders)."""
    import av
    import numpy as np
    out, total = [], 0
    with av.open(path) as f:
        resampler = av.AudioResampler(format="s16", layout="mono", rate=RATE)
        for frame in f.decode(audio=0):
            for r in resampler.resample(frame):
                a = r.to_ndarray().reshape(-1)
                out.append(a)
                total += len(a)
            if total > max_s * RATE:
                print(f"recording cut at {max_s / 3600:.0f} h", flush=True)
                break
        for r in resampler.resample(None):
            out.append(r.to_ndarray().reshape(-1))
    a = np.concatenate(out) if out else np.zeros(0, dtype=np.int16)
    return a.astype(np.float32) / 32768.0


def speech_spans(audio) -> List[Tuple[int, int]]:
    """Where the speech is, as ``(start, end)`` sample offsets: the Silero VAD that comes with
    faster-whisper, which also cuts any stretch longer than :data:`CHUNK_S` at its longest pause."""
    quiet_onnxruntime()
    from faster_whisper.vad import VadOptions, get_speech_timestamps
    found = get_speech_timestamps(audio, VadOptions(max_speech_duration_s=CHUNK_S - 1, min_silence_duration_ms=300,
                                                    speech_pad_ms=200), sampling_rate=RATE)
    return [(int(s["start"]), int(s["end"])) for s in found]


def chunks(spans: Sequence[Tuple[int, int]], max_s: float = CHUNK_S, rate: int = RATE) -> List[Tuple[int, int]]:
    """Speech spans gathered into pieces of at most ``max_s`` seconds, each ending where a span ends (in a
    pause). The short pauses between spans in one piece stay in it. A span longer than that on its own
    (the VAD should not give one) is cut into equal parts."""
    limit = int(max_s * rate)
    out: List[Tuple[int, int]] = []
    for start, end in spans:
        if end <= start:
            continue
        if out and end - out[-1][0] <= limit:
            out[-1] = (out[-1][0], end)
            continue
        parts = max(1, -(-(end - start) // limit))
        step = -(-(end - start) // parts)
        out.extend((s, min(s + step, end)) for s in range(start, end, step))
    return out


_EN = set("the and to of is it that you i we my this for with on was are have be what can will "
          "please would there they not but your me".split())
_FR = set("le la les de des du et est je tu il elle nous vous que qui pas pour dans ce au sur avec "
          "mais une un ça c j suis sont ai on ne".split())


def guess_language(text: str) -> str:
    """``en``, ``fr`` or ``auto`` (too few words to say) from the commonest little words: Parakeet hears
    either language without being told and does not say which it heard."""
    import re
    words = re.findall(r"[^\W\d_]+", text.casefold())
    en = sum(w in _EN for w in words)
    fr = sum(w in _FR for w in words)
    if en + fr < 2 or en == fr:
        return "auto"
    return "en" if en > fr else "fr"


def give_back_memory() -> None:
    """Hand the memory a dropped model has freed back to the system.

    Without this glibc keeps it: each recording has its own thread, so each load of the model lands in
    another of glibc's arenas and about 600 MB stayed behind every time it was dropped (19 Dec: 3.8 GB
    after six loads, and the machine ran out). With it an unloaded service is at about 90 MB."""
    try:
        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except (OSError, AttributeError):        # not glibc (a Mac, Alpine)
        pass


ENGINES = ("parakeet", "whisper")


class Transcriber:
    """One model at a time, loaded when first needed and dropped after ``idle_s`` without use.

    ``engine`` ``parakeet`` (the default since 4 Dec): NVIDIA Parakeet TDT 0.6B v3 on sherpa-onnx, the
    house speaker's model, English and French without being told which. A recording is read whole
    (:func:`decode`), brought up to a speaking level (:func:`normalise`), cut at its pauses into pieces
    Parakeet hears well (:func:`speech_spans`, :func:`chunks`) and the pieces' words joined. If Parakeet
    will not load, Whisper does the recording instead and the log says so.

    ``whisper``: faster-whisper with Whisper small (the engine until 4 Dec), told the household words
    as ``hotwords``. Both put the words right afterwards and near misses of known names (household_words.put_right)."""

    def __init__(self, model_path: str = "/models/whisper", idle_s: int = 600, threads: int = 0,
                 words: Optional[Callable[[], List[Dict[str, Any]]]] = None,
                 engine: str = "parakeet", parakeet_path: str = "/models/parakeet",
                 names: Optional[Callable[[], List[str]]] = None):
        self.model_path, self.parakeet_path, self.idle_s, self.threads = model_path, parakeet_path, idle_s, threads
        self.engine = engine if engine in ENGINES else "parakeet"
        self.words = words or (lambda: [])          # Settings › Household words
        self.names = names or (lambda: [])          # and the names known automatically
        self._model = None
        self._loaded = ""                           # which engine _model is
        self._lock = threading.Lock()
        self._last = 0.0
        if idle_s > 0:
            threading.Thread(target=self._reap, daemon=True).start()

    def _reap(self) -> None:
        while True:
            time.sleep(30)
            with self._lock:
                if self._model is not None and time.monotonic() - self._last > self.idle_s:
                    self._model, self._loaded = None, ""
                    give_back_memory()
                    print("model unloaded after a quiet spell", flush=True)

    # ── loading ──────────────────────────────────────────────────────────────────────────────

    def _load_parakeet(self):
        import numpy as np
        import sherpa_onnx
        d = self.parakeet_path
        rec = sherpa_onnx.OfflineRecognizer.from_transducer(
            encoder=f"{d}/encoder.int8.onnx", decoder=f"{d}/decoder.int8.onnx", joiner=f"{d}/joiner.int8.onnx",
            tokens=f"{d}/tokens.txt", num_threads=self.threads or min(4, os.cpu_count() or 1),
            model_type="nemo_transducer")
        st = rec.create_stream()                    # once, so the first recording is not slow
        st.accept_waveform(RATE, np.zeros(1600, dtype=np.float32))
        rec.decode_stream(st)
        return rec

    def _load_whisper(self):
        quiet_onnxruntime()
        from faster_whisper import WhisperModel
        return WhisperModel(self.model_path, device="cpu", compute_type="int8", cpu_threads=self.threads)

    def _ensure(self) -> str:
        """The engine to use, loaded. Called with the lock held."""
        want = self.engine
        if self._model is not None and self._loaded == want:
            return want
        started = time.monotonic()
        if want == "parakeet":
            try:
                self._model, self._loaded = self._load_parakeet(), "parakeet"
                print(f"parakeet loaded in {time.monotonic() - started:.1f} s", flush=True)
                return "parakeet"
            except Exception as e:
                print(f"parakeet would not load ({type(e).__name__}); using whisper instead", flush=True)
                if self._loaded == "whisper" and self._model is not None:
                    return "whisper"
                started = time.monotonic()
        self._model, self._loaded = self._load_whisper(), "whisper"
        print(f"whisper loaded in {time.monotonic() - started:.1f} s", flush=True)
        return "whisper"

    # ── hearing ──────────────────────────────────────────────────────────────────────────────

    def _parakeet(self, audio) -> str:
        import numpy as np
        rec = self._model
        quiet = np.zeros(RATE // 2, dtype=np.float32)
        texts = []
        for start, end in chunks(speech_spans(audio)):
            st = rec.create_stream()
            # Half a second of quiet either side: without it the first word was sometimes misheard
            # (4 Dec, a French Piper voice: "Ce matin" came back as "The matin").
            st.accept_waveform(RATE, np.concatenate([quiet, audio[start:end], quiet]))
            rec.decode_stream(st)
            texts.append(str(st.result.text or "").strip())
        return " ".join(t for t in texts if t)

    def _whisper(self, audio, language: Optional[str], words, names=()) -> Tuple[str, str]:
        # hotwords: Whisper is told the names before it listens (28 Nov: it then spelled every
        # test name right; docs/voice-notes.md). What it still gets wrong is put right afterwards.
        hot = hw.hotwords(words, names=names) if (hw and (words or names)) else ""
        segments, info = self._model.transcribe(audio, language=language or None, vad_filter=True,
                                                **({"hotwords": hot} if hot else {}))
        return " ".join(s.text.strip() for s in segments).strip(), info.language

    def transcribe(self, path: str, language: Optional[str] = None, agent: Optional[str] = None) -> dict:
        """``{"text", "language", "duration", "engine", "gain_db"}``; the last two are for the log only. ``agent``:
        whose recording it is, so its household's words are used (several households: household_words.Watched)."""
        with self._lock:                 # one recording at a time; others wait their turn
            engine = self._ensure()
            audio, gain = normalise(decode(path))
            words = _for(self.words, agent) if hw else []
            names = _for(self.names, agent) if hw else []
            if engine == "parakeet":
                text = self._parakeet(audio)
                heard = language or guess_language(text)
            else:
                text, heard = self._whisper(audio, language, words, names)
            if words or names:
                text = hw.put_right(text, words, names)
            self._last = time.monotonic()
            return {"text": text, "language": heard, "duration": round(len(audio) / RATE, 2),
                    "engine": engine, "gain_db": gain}


def _for(get: Callable[..., Any], agent: Optional[str]) -> Any:
    """The words (or names) for this agent's household, from a getter that may not know about agents."""
    if agent:
        try:
            return get(agent=agent)
        except TypeError:
            pass
    return get()


def make_handler(tokens: Mapping[str, str], transcribe: Callable[..., dict]):
    class Handler(BaseHTTPRequestHandler):
        server_version = "logos-voice"

        def log_message(self, *args) -> None:      # our own log lines only; never the words
            pass

        def _send(self, status: int, body, content_type: str = "application/json") -> None:
            data = body.encode() if isinstance(body, str) else json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _error(self, status: int, message: str) -> None:
            self._send(status, {"error": {"message": message}})

        def do_GET(self) -> None:
            if self.path == "/health":
                return self._send(200, {"ok": True})
            self._error(404, "not found")

        def do_POST(self) -> None:
            if self.path.split("?", 1)[0] != PATH:
                return self._error(404, "not found")
            agent = agent_for(tokens, self.headers.get("Authorization", ""))
            if agent is None:
                return self._error(401, "unknown token")
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = 0
            if length <= 0:
                return self._error(400, "empty request")
            if length > MAX_UPLOAD:
                return self._error(413, "recording too large (100 MB at most)")
            try:
                fields, upload = parse_form(self.headers.get("Content-Type", ""), self.rfile.read(length))
            except BadRequest as e:
                return self._error(400, str(e))
            if not upload or not upload[1]:
                return self._error(400, "no audio file in the request")
            suffix = os.path.splitext(upload[0])[1][:8] or ".audio"
            started = time.monotonic()
            with tempfile.NamedTemporaryFile(suffix=suffix) as f:
                f.write(upload[1])
                f.flush()
                try:
                    try:
                        result = transcribe(f.name, fields.get("language") or None, agent=agent)
                    except TypeError:            # a transcriber that does not take the agent (tests)
                        result = transcribe(f.name, fields.get("language") or None)
                except Exception as e:
                    print(f"{agent}: could not transcribe ({type(e).__name__})", flush=True)
                    return self._error(422, "could not read that recording")
            engine, gain = result.pop("engine", ""), result.pop("gain_db", 0.0)
            print(f"{agent}: {result.get('duration', '?')} s of {result.get('language', '?')} "
                  f"in {time.monotonic() - started:.1f} s" + (f" ({engine}" + (f", +{gain:g} dB" if gain else "") + ")" if engine else ""),
                  flush=True)
            if fields.get("response_format") == "text":
                return self._send(200, result["text"] + "\n", "text/plain; charset=utf-8")
            self._send(200, result)

    return Handler


def main() -> int:
    with open(os.environ.get("VOICE_CONFIG", "/data/config.json")) as f:
        tokens = json.load(f)["agents"]
    watched = hw.Watched(os.environ.get("VOICE_WORDS", "/data/words.json")) if hw else None
    model = Transcriber(os.environ.get("VOICE_MODEL", "/models/whisper"),
                        idle_s=int(os.environ.get("VOICE_IDLE_UNLOAD_S", "600")),
                        threads=int(os.environ.get("VOICE_THREADS", "0")),
                        words=watched.entries if watched else None, names=watched.names if watched else None,
                        engine=os.environ.get("VOICE_ENGINE", "parakeet").strip().lower(),
                        parakeet_path=os.environ.get("VOICE_PARAKEET", "/models/parakeet"))
    port = int(os.environ.get("VOICE_PORT", "8093"))
    server = ThreadingHTTPServer(("0.0.0.0", port), make_handler(tokens, model.transcribe))
    print(f"voice: {model.engine}, listening on {port} for {', '.join(sorted(tokens)) or 'no agents'}", flush=True)
    server.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
