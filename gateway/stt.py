"""Speech-to-text for the house speaker, and who said it (Voice VO.1).

Home Assistant sends what the speaker heard after the wake word to this server over the Wyoming
protocol (Settings > Devices & services > Wyoming Protocol, like the speaker voices in
gateway/tts.py) and gets the words back (Parakeet TDT 0.6B v3: English and French, whichever is
spoken, as quick as v2, the English-only model Home Assistant's own Whisper add-on picks by default). From the same audio it works out a voice embedding
(CAM++, sherpa-onnx) and keeps it in memory for 30 minutes under a hash of the words. When the
words then arrive at ``POST /api/v2/voice/converse``, the dashboard asks for that embedding and
compares it with the voice prints it holds (gateway/voice_id.py). The prints never come here.

Two doors, kept apart:

- **Wyoming (the LAN):** speech in, words out. No login (Wyoming has none), no tokens behind it, and
  nothing else is answered.
- **HTTP (127.0.0.1 only, with a token only the dashboard has):** ``GET /heard`` (the embedding
  of recent words, by hash), ``POST /embed`` (a recording from Settings › Your voice -> its quality
  and embeddings) and ``GET /cohort`` (the reference voices' embeddings, for setting a print's
  strictness; ``?channel=speaker``: the same voices made to sound like the house speaker, cut to the
  length of a spoken command, for the speaker's own strictness). The recording goes to a temporary file, is decoded and deleted.
  ``POST /words`` (Settings › Household words, gateway/household_words.py): the names it gets wrong
  and what it writes instead; every transcript is put right with them (whole words only). With them,
  ``names``: the names Logos knows automatically (people, agents, birthdays, places in the calendars);
  a near miss of one is put right too (household_words.fix_names). Kept in memory, never logged: the
  dashboard sends both again every minute, so a restarted container has them back.

  ``POST /learn`` ``{"keep": true}`` (gateway/voice_learn.py, 2 Dec): someone in the house has switched on
  "Help the speaker learn my voice". Only then is a command's speech (the trimmed part, 16 kHz mono) held
  in memory, for ``AUDIO_KEEP_S`` at most, and ``GET /clip?id=N`` hands it to the dashboard once (and
  drops it). The dashboard keeps it only for a person who opted in and whose voice was clearly
  recognised; everything else simply expires here. ``{"keep": false}`` drops what is held at once.

What followed the request is dropped before the words are made (6 Dec, :func:`find_trim`): a TV keeps Home
Assistant listening, and the fixed commands need the request alone. ``STT_TRIM=0`` keeps everything.

The speaker's TV (16 Dec; the dashboard says whether it is on, ``POST /tv``, and unknown is off, then nothing below
differs): a firmer trim (``find_trim(firm=True)``), the voice that said the name (:func:`opening_voice`), and the
boundaries a command at the front of the sentence is judged by (:func:`find_bounds`, :func:`front_words`: word counts,
numbers only, in the row the dashboard asks for). See docs/speaker.md, "When a TV keeps the speaker listening".

Ending the turn (7 Dec, off unless ``STT_END=1``; not yet tried on the real speaker). Home Assistant's own Wyoming
client reads nothing until it has sent all the audio, so nothing here can end its listening. A client that reads
while it sends says so first (the event ``logos-stream``; the Logos integration for Home Assistant does). For that
client only, at each pause in the audio so far (:class:`Turn`; a few times a turn at most) the words so far are
made and sent (``logos-heard``: ``{"text", "samples"}``). The client asks Logos whether they are a whole request
Logos does itself (``POST /api/v2/voice/complete``, gateway/voice_complete.py: this container holds no token for
the dashboard and never calls out), and when they are it stops sending: ``logos-end`` ``{"why": "complete",
"samples"}``, then the usual end of audio. The words are then made from the audio up to that pause alone.
``STT_LISTEN_MAX_S`` (off by default): after that many seconds the same client is told to stop (``logos-stop``).
A client that does not say ``logos-stream`` is sent none of this, and a server without it ignores the event: either
side works with the other as before.

Gap-free start (8 Dec, speaker test ``gap_free_start``). Home Assistant sends the wake word service everything until
the Detection reaches it, and speech-to-text only what comes after; the spotter fires 0.3-0.7 s after the name ends,
so "Alexa, turn on the balcony" said in one breath arrived here as "balcony". The wake word service now keeps the last
seconds of its stream in memory and, at a wake, sends them here (the event ``logos-wake-fill``, with a key only the
two containers have: :class:`Fills`). The last :data:`FILL_TAKE_S` before Home Assistant's stream starts (lined up by
cross-correlation, :func:`fill_prefix`) go in front of it, the words are made from the two together, name and all,
and everything up to the name is dropped from the words (:func:`after_name`, by Parakeet's own token times). Cutting
the audio at the name's end instead left pieces of it ("Next a turn on the balcony", "Lexaturn …"): measured, below
and docs/speaker.md. In memory only, used once, gone after :data:`FILL_KEEP_S`.

Never logged or kept: the words and the audio. The log line has the length, the speech found and
the time taken. Runs in the ``logos-stt`` container (infra/stt/Dockerfile; gateway/stt_host.py).
Stdlib only apart from what :func:`main` imports, so the logic can be tested without the models.
"""
from __future__ import annotations

#: Sent instead of no words at all. Home Assistant answers an empty hearing by listening again, and goes on doing so
#: while a conversation is open (1 Dec: minutes of the mic opening and closing until the TV said something).
#: These words go on to Logos like any others, and it ends the turn there: nothing said, the mic closed.
NOTHING_HEARD = "[nothing heard]"
#: 7 Dec: speech was heard (:data:`UNCLEAR_SPEECH_S` or more) and no words were made of it. gateway/voice_converse.py
#: keeps a record of it, and says it did not catch that (speaker test ``unclear_sorry``, gateway/speaker_tests.py).
UNCLEAR = "[unclear]"
UNCLEAR_SPEECH_S = 0.8
# Speaker test ``unclear_capture`` (7 Dec): while on, unclear speech is kept here (in the container's memory, gone
# when it stops; ``docker cp logos-stt:/tmp/clips .``), a .wav and what was measured, 20 at most.
CLIPS_DIR = "/tmp/clips"
CLIPS_MAX = 20
# Speaker test ``record_commands`` (31 Dec): while on, every command's whole audio is held here, in the container's memory,
# until the dashboard fetches it (gateway/speaker_recordings.py, every minute) or REC_HOLD_S has passed.
REC_DIR = "/tmp/recordings"
REC_MAX = 20
REC_HOLD_S = 600

import glob
import hmac
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Dict, List, Mapping, Optional
from urllib.parse import parse_qs, urlparse

try:                                     # mounted beside this file in the container
    import voiceprint as vp              # type: ignore
except ImportError:                      # the gateway's tests
    from gateway import voiceprint as vp
try:
    import stt_tail                      # type: ignore  (16 Dec, speaker test tv_end; absent from an older container)
except ImportError:
    try:
        from gateway import stt_tail
    except ImportError:
        stt_tail = None                  # type: ignore
try:
    import household_words as hw         # type: ignore
except ImportError:
    try:
        from gateway import household_words as hw
    except ImportError:                  # a container made before it was mounted: no words until `up`
        hw = None                        # type: ignore

WYOMING_PORT = 10300                     # Wyoming's usual port for speech-to-text
HTTP_PORT = 8101
KEEP_S = 1800                            # 30 min: the words reach voice/converse within a second or two, but
                                         # Settings › Your voice can say "That was me" for half an hour
MAX_HEARD = 100
MAX_AUDIO_S = 30                         # a spoken command; Home Assistant stops listening well before
CHECK_NAME = "logos-wake-check"          # gateway/wake.py's second check: words only, nothing kept
MAX_UPLOAD = 4 * 1024 * 1024             # an enrolment recording: 15 s of browser audio is about 60 KB
MAX_WORDS_BODY = 256 * 1024              # Settings › Household words: 100 words at most, a few KB
AUDIO_KEEP_S = 120                       # a command's speech, for the dashboard to keep (opt-in): then dropped
MAX_AUDIO_HELD = 10

# ── Dropping what came after the request (6 Dec) ─────────────────────────────────────────────
# Home Assistant decides when the person has finished, and a TV keeps it listening (up to about 15 s). The fixed
# commands need the whole sentence and nothing more, so what follows the request is dropped here before the words
# are made: after a pause, when the rest is clearly not the person going on. Wrongly cutting a person off is worse
# than keeping TV words, so every value below leans towards keeping. They were set on read speech made to sound like
# the speaker (the image's reference voices, :func:`speaker_like`; figures in docs/speaker.md, "When a TV keeps the
# speaker listening"), NOT on the real speaker, which levels its sound and so narrows the very difference in
# loudness this looks for. ``STT_TRIM=0`` switches it off.
TRIM_FRAME_S = 0.02            # levels are measured per 20 ms, as gateway/voiceprint.py does
TRIM_PAUSE_S = 0.6             # a pause is this long: the gaps inside a sentence are mostly under 0.3 s. A longer
                               # one of the person's own costs nothing: what follows it is then compared
TRIM_PAUSE_DROP_DB = 20.0      # and this far under the request's loud level (its 90th percentile): a real gap. At
                               # 10 dB the soft end of a sentence counted as a pause and half the test sentences
                               # lost their last words; at 20 dB none did. The price: a TV less than 20 dB under
                               # the request leaves no pause until it pauses itself
TRIM_MIN_SPEECH_S = 0.5        # the request must have this much sound near its loud level before a pause counts:
                               # a click or a cough is not a request to compare the rest with
TRIM_SPEECH_FLOOR_DB = -40.0   # and that loud level must be above this (dBFS). The levelled speaker sends speech at
                               # about -10 and the room at -45 to -51 (docs/speaker.md); quieter than -40 the measure
                               # is not trusted and nothing is dropped
TRIM_QUIETER_DB = 15.0         # "clearly quieter": the loudest 0.2 s of everything after the pause stays 15 dB
                               # under the request's loud level. One loud moment anywhere in the rest keeps it all.
                               # At 12 dB a person going on 6 dB softer lost words in 3% of the tests and 9 dB
                               # softer in 20%; at 15 dB in 2 and 10 of 119. The price: loudness alone rarely
                               # drops a TV 15 dB down; one 20 dB down is dropped 9 times in 10
TRIM_TAIL_PEAK_S = 0.2         # the rest is judged by its loudest 0.2 s (a short word such as "off" lasts that long),
                               # the request by its 90th percentile: both lean towards keeping
TRIM_MIN_TAIL_S = 2.5          # nothing is dropped unless this much follows the pause. With nothing else to hear,
                               # Home Assistant stops about a second after the last word, so less than this is its
                               # own wait and perhaps a soft last word; more means something kept it listening
TRIM_KEEP_AFTER_S = 0.3        # kept of the pause itself, so the last word's ending is never clipped
# A different voice (CAM++, the model the voice prints use): only looked at when the rest is not clearly quieter,
# and never enough on its own.
TRIM_VOICE_MIN_S = 2.0         # each side needs this much sound. On 2 s pieces no voice scored under 0.34 against
                               # itself (120 speaker-like pairs; on 1 s pieces as low as 0.13), so a short request
                               # is never compared: loudness alone decides
TRIM_VOICE_UNLIKE = 0.15       # cosine below this = another voice: less than half the lowest same-voice score.
                               # Only about half of different-voice pairs are under it, so many TV voices are NOT
                               # caught; and in the pause tests it took one person going on 9 dB softer for
                               # another voice once in 357 comparisons
TRIM_VOICE_QUIETER_DB = 3.0    # and the rest must also be at least a little quieter than the request
TRIM_VOICE_SPAN_S = 4.0        # the first 4 s of the rest are compared with the last 4 s before the pause
TRIM_VOICE_TRIES = 2           # at most two comparisons a request (50 to 90 ms each, measured 6 Dec), so a TV
                               # with many pauses cannot add more than about 0.2 s
# ── With the speaker's TV on (16 Dec; speaker tests tv_firm_trim, tv_opening_voice, tv_front_command) ─────────────
# Logos reads the TV's state (gateway/speaker_tv.py) and tells this service (POST /tv, kept :data:`TV_STATE_TTL_S`, so a
# dashboard that stops saying so means "off"). Nothing below happens without it: unknown is off, and the cautious
# values above apply exactly as before. The firm values below were chosen on the synthetic cases of tests/unit/
# test_stt.py (figures in docs/speaker.md); the real speaker is not yet measured.
TV_STATE_TTL_S = 30.0          # the TV is "on" this long after the dashboard last said so
TV_PAUSE_S = 0.6               # firm: a pause, unchanged. At 0.5 s with a 2.0 s tail, a soft afterthought of 0.8 s, 14 dB
                               # under the request, was taken for the TV in 60 of 60 synthetic cases; at 0.6 s, in none
TV_PAUSE_DROP_DB = 14.0        # firm: this far under the request's loud level (was 20 dB), so a TV 14 to 20 dB down leaves one
TV_QUIETER_DB = 12.0           # firm: the rest's loudest 0.2 s this far under (was 15 dB). Measured 6 Dec at this value:
                               # a person going on 6 dB softer lost words in 3% of 119 and 9 dB softer in 20%: the price.
                               # Synthetic: a person going on 11 dB softer is kept, one 12 dB softer is not
TV_MIN_TAIL_S = 2.5            # firm: this much must follow the pause, unchanged. At 2.0 s a soft afterthought of 1.2 s
                               # was lost (60 of 60 synthetic); at 2.5 s it is kept
TV_VOICE_TRIES = 3             # firm: voice comparisons a request (was 2), each 50 to 90 ms
# A command at the front of the sentence: where the level falls and stays down, even with no pause (measured, not decided
# here: gateway/voice_converse.py decides, with the words). Never cuts anything.
FRONT_PAUSE_S = 0.4            # the level stays this far down for this long
FRONT_DROP_DB = 6.0            # under the request's loud level
FRONT_MIN_REST_S = 1.5         # and at least this much audio follows (less is Home Assistant's own wait)
FRONT_MAX = 3                  # boundaries reported, the first ones
# The voice that said the name: the opening stretch is the reference, later stretches of another voice are dropped.
OPEN_REF_S = 2.5               # the reference: the first this much of what was heard after the name
OPEN_MIN_S = 2.0               # it needs this much sound, and each stretch compared the same of OPEN_MIN_WIN_S: below
                               # that nothing is dropped (on 1 s pieces the same voice scored as low as 0.13)
OPEN_WIN_S = 2.0               # stretches compared, one after the other
OPEN_MIN_WIN_S = 1.5
OPEN_WINDOWS = 4               # at most this many looked at: 5 embeddings, about 0.15 to 0.45 s
OPEN_UNLIKE = 0.15             # as TRIM_VOICE_UNLIKE
OPEN_NEED = 2                  # this many stretches in a row must be another voice
OPEN_GAP_DB = 6.0              # the cut falls in the first other-voice stretch's quietest 60 ms when that is this far under
                               # its median level, else at its end
LISTEN_LIMIT_S = 14.5          # audio this long ran to Home Assistant's own limit (about 15 s), not to a pause

# ── Ending the turn (7 Dec; off unless STT_END=1) ────────────────────────────────────────────
# For a client that reads while it sends (it says ``logos-stream``). The pause is found as above, by level; what
# decides is never the pause but the words: only a whole request Logos does itself ends the turn (the client asks
# the dashboard), so these values need not lean as far towards waiting as the ones above.
STREAM_EVENT = "logos-stream"  # client -> here, before the audio: "I read while I send"
HEARD_EVENT = "logos-heard"    # here -> client, at a pause: {"text": the words so far, "samples": how much audio}
END_EVENT = "logos-end"        # client -> here, before the end of audio: {"why": "complete", "samples": as sent}
STOP_EVENT = "logos-stop"      # here -> client: {"why": "limit"}, the listening limit below was reached
TAIL_EVENT = "logos-tail"      # here -> client (speaker test tv_end): {"samples": as in logos-heard, "quiet": seconds}: since
                               # that pause everything stayed clearly under the request (gateway/stt_tail.py)
END_PAUSE_S = 0.4              # a pause is this long here: the gaps inside a sentence are mostly under 0.3 s
END_TRIES = 3                  # the words so far are made at most this many times a turn. Each costs 0.11 to
                               # 0.16 s for 1 to 3 s of audio and 0.39 s for 8 s (measured 7 Dec in the image, 4
                               # threads; docs/speaker.md), so a TV full of pauses cannot keep the processor busy
END_MIN_LIMIT_S, END_MAX_LIMIT_S = 3.0, 14.0     # STT_LISTEN_MAX_S outside these is off: under 3 s cuts requests
                                                 # short, and Home Assistant's own limit comes at about 15 s

# ── Gap-free start (8 Dec; speaker test gap_free_start) ─────────────────────────────────────
FILL_EVENT = "logos-wake-fill"  # wake service -> here: {"key", "at", "phrase", "rate", "detected"} + the audio
FILL_FRESH_S = 3.0             # a request's stream must start at most this long after the wake it is filled from
FILL_EARLY_S = 1.0             # … or this long before it (the wake's stamp is taken just after its Detection)
FILL_KEEP_S = 30.0             # a fill not taken by then is dropped
FILL_HELD = 4                  # and never more than this many held
FILL_MAX_IN_S = 8.0            # a fill longer than this is refused (the wake service sends about 3.5 s)
FILL_TAKE_S = 2.5              # put in front of a request at most: the name and what followed it. The name ends
                               # 0.3-0.7 s before Home Assistant's stream starts and lasts about half a second; 1.5 s
                               # once lost a name heard as "Alexor" (8 Dec, 32 synthetic requests), 2.0 and 2.5 none
FILL_ALIGN_S = 0.5             # the start of Home Assistant's stream looked for in the fill
FILL_MIN_OVERLAP_S = 0.1       # an overlap shorter than this is not looked for
FILL_MATCH = 0.8               # normalised cross-correlation: the same audio (a sample-exact copy scores 1.0)
FILL_QUIET_DB = -60.0          # a stream start quieter than this cannot be told apart: no overlap is assumed
FILL_CALLS = {"hey", "hi", "ok", "okay", "hello", "dis", "salut", "bonjour"}    # a call before a name ("Hey Juno")

class Heard:
    """Recent embeddings, by the hash of their words. In memory only. While ``keep_audio`` (someone opted in
    to "Help the speaker learn my voice"), each command's speech too, for :data:`AUDIO_KEEP_S` at most."""

    def __init__(self, keep_s: float = KEEP_S):
        self.keep_s = keep_s
        self._rows: List[dict] = []
        self._lock = threading.Lock()
        self._n = 0
        self.keep_audio = False
        self._audio: Dict[int, tuple] = {}          # row id -> (when, 16-bit PCM)

    def add(self, text: str, embedding: Optional[List[float]], quality: Mapping[str, Any], now: Optional[float] = None,
            audio: Optional[bytes] = None) -> int:
        now = time.time() if now is None else now
        with self._lock:
            self._n += 1
            self._rows = [r for r in self._rows if now - r["at"] <= self.keep_s][-(MAX_HEARD - 1):]
            self._rows.append({"id": self._n, "key": vp.heard_key(text), "at": now, "embedding": embedding, **dict(quality)})
            self._drop_old(now)
            if audio and self.keep_audio:
                self._audio[self._n] = (now, audio)
                while len(self._audio) > MAX_AUDIO_HELD:
                    self._audio.pop(min(self._audio))
            return self._n

    def _drop_old(self, now: float) -> None:
        for k in [k for k, (at, _) in self._audio.items() if now - at > AUDIO_KEEP_S]:
            del self._audio[k]

    def set_keep(self, keep: bool) -> bool:
        with self._lock:
            self.keep_audio = bool(keep)
            if not self.keep_audio:
                self._audio.clear()
            return self.keep_audio

    def take_audio(self, row_id: int, now: Optional[float] = None) -> Optional[bytes]:
        """A command's speech, once (it is dropped here as it is handed over); None when not held."""
        now = time.time() if now is None else now
        with self._lock:
            self._drop_old(now)
            got = self._audio.pop(row_id, None)
        return got[1] if got else None

    def find(self, key: str = "", now: Optional[float] = None) -> List[dict]:
        """Rows for these words (newest first); without a key, every recent row."""
        now = time.time() if now is None else now
        with self._lock:
            rows = [r for r in self._rows if now - r["at"] <= self.keep_s and (not key or r["key"] == key)]
        return [{k: v for k, v in r.items() if k != "key"} for r in reversed(rows)]


def authorised(token: str, header: str) -> bool:
    given = header[7:].strip() if (header or "").startswith("Bearer ") else ""
    return bool(token) and bool(given) and hmac.compare_digest(given.encode(), token.encode())


class Ears:
    """The two models, loaded at start and kept (the speaker should not wait for them): Parakeet v3 for the
    words (NVIDIA's speech-to-text, English and French without being told which) and
    CAM++ for the voice. Both run on sherpa-onnx."""

    def __init__(self, words_dir: str, speaker_model: str, cohort_dir: str, threads: int = 4,
                 trim: Optional[bool] = None, end: Optional[bool] = None, limit_s: float = 0.0, fill_key: str = ""):
        self.words_dir, self.speaker_model, self.cohort_dir, self.threads = words_dir, speaker_model, cohort_dir, threads
        # 8 Dec: the audio around a wake, from the wake word service (gap_free_start); without its key, never taken
        self.fill_key = fill_key
        self.fills = Fills()
        # 7 Dec: None (not set in the speaker file): the speaker test's switch decides (self.tests, from POST /words).
        self.trim = trim                         # drop what follows the request (find_trim); STT_TRIM=0: off
        self.end = end                           # send the words so far at a pause (Turn); STT_END=1: on
        self.tests: Dict[str, Any] = {}          # the speaker tests that apply here (gateway/speaker_tests.py for_stt)
        self.tv_at = 0.0                         # 16 Dec: when the dashboard last said the speaker's TV is on (0: never)
        self.last_timed: Any = None              # the tokens of the last transcription (for front_words)
        self.limit_s = limit_s if END_MIN_LIMIT_S <= limit_s <= END_MAX_LIMIT_S else 0.0    # STT_LISTEN_MAX_S
        self._words = self._extractor = None
        self._cohorts: Dict[str, List[List[float]]] = {}
        self._lock = threading.Lock()
        # Settings › Household words, from the dashboard (POST /words). Parakeet's own hotwords (sherpa-onnx
        # modified_beam_search with a hotwords file) are not used: in tests on 28 Nov they turned clean
        # transcripts into dots and digits (docs/voice-notes.md). The words are put right afterwards instead, and
        # near misses of the names Logos knows automatically (4 Dec; in memory only, never logged).
        self.household: List[Dict[str, Any]] = []
        self.names: List[str] = []

    def set_household(self, entries: Any, names: Any = None) -> int:
        self.household = hw.clean(entries) if hw else []
        self.names = hw.clean_names(names) if hw else []
        return len(self.household)

    def set_tests(self, tests: Any) -> None:
        """The speaker tests' switches (7 Dec), sent with the household words: true or false, and a time."""
        if isinstance(tests, Mapping):
            self.tests = {k: v for k, v in tests.items() if isinstance(k, str) and len(k) <= 40
                          and isinstance(v, (bool, int, float))}
        if not self.capturing():
            drop_clips()
        drop_old(REC_DIR, REC_HOLD_S)

    def set_tv(self, on: Any, now: Optional[float] = None) -> bool:
        """The dashboard's word on the speaker's TV (``POST /tv``). Anything but a plain true is "off"."""
        self.tv_at = (time.time() if now is None else now) if on is True else 0.0
        return self.tv_on(now)

    def tv_on(self, now: Optional[float] = None) -> bool:
        """The TV is on as of the dashboard's last word, which goes stale: not heard for :data:`TV_STATE_TTL_S` is off."""
        return self.tv_at > 0 and 0 <= (time.time() if now is None else now) - self.tv_at <= TV_STATE_TTL_S

    def tv_does(self, test: str, now: Optional[float] = None) -> bool:
        """TV on, and the speaker test ``test`` (on unless the dashboard said otherwise)."""
        return self.tv_on(now) and self.tests.get(test, True) is not False

    def trimming(self) -> bool:
        return self.trim if self.trim is not None else self.tests.get("stt_trim", True) is not False

    def ending(self) -> bool:
        return self.end if self.end is not None else self.tests.get("stt_end", False) is True

    def tailing(self) -> bool:
        """Speaker test ``tv_end`` (16 Dec): report a pause that stays clearly quiet (gateway/stt_tail.py)."""
        return stt_tail is not None and self.tests.get("tv_end", False) is True

    def filling(self) -> bool:
        """Gap-free start (8 Dec): the speaker test's switch, and a key to take the wake service's audio with."""
        return bool(self.fill_key) and self.tests.get("gap_free_start", FILL_DEFAULT) is not False

    def capturing(self, now: Optional[float] = None) -> bool:
        try:
            return (time.time() if now is None else now) < float(self.tests.get("capture_until") or 0)
        except (TypeError, ValueError):
            return False

    def recording(self, now: Optional[float] = None) -> bool:
        """Speaker test ``record_commands`` (31 Dec): every command is recorded, until the time the dashboard gave."""
        try:
            return (time.time() if now is None else now) < float(self.tests.get("record_until") or 0)
        except (TypeError, ValueError):
            return False

    def words(self):
        if self._words is None:
            import numpy as np
            import sherpa_onnx
            started = time.monotonic()
            d = self.words_dir
            self._words = sherpa_onnx.OfflineRecognizer.from_transducer(
                encoder=f"{d}/encoder.int8.onnx", decoder=f"{d}/decoder.int8.onnx", joiner=f"{d}/joiner.int8.onnx",
                tokens=f"{d}/tokens.txt", num_threads=self.threads, model_type="nemo_transducer")
            st = self._words.create_stream()                       # once, so the first command is not slow
            st.accept_waveform(vp.RATE, np.zeros(1600, dtype=np.float32))
            self._words.decode_stream(st)
            print(f"words model loaded in {time.monotonic() - started:.1f} s", flush=True)
        return self._words

    def extractor(self):
        if self._extractor is None:
            import sherpa_onnx
            self._extractor = sherpa_onnx.SpeakerEmbeddingExtractor(
                sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=self.speaker_model, num_threads=2))
        return self._extractor

    def embed(self, audio) -> List[float]:
        import numpy as np
        ex = self.extractor()
        st = ex.create_stream()
        st.accept_waveform(vp.RATE, np.asarray(audio, dtype=np.float32))
        st.input_finished()
        return vp.normalise(ex.compute(st))

    def transcribe(self, audio) -> str:
        import numpy as np
        rec = self.words()
        st = rec.create_stream()
        st.accept_waveform(vp.RATE, np.asarray(audio, dtype=np.float32))
        rec.decode_stream(st)
        try:
            r = st.result
            self.last_timed = (list(r.tokens), list(r.timestamps), list(getattr(r, "durations", None) or []))
        except Exception:
            self.last_timed = None
        text = str(st.result.text or "").strip()
        return hw.put_right(text, self.household, self.names) if hw else text

    def _timed(self, audio) -> tuple:
        """Parakeet's tokens for ``audio`` with their start times and durations (8 Dec, for :func:`after_name`).
        The caller holds the lock."""
        import numpy as np
        rec = self.words()
        st = rec.create_stream()
        st.accept_waveform(vp.RATE, np.asarray(audio, dtype=np.float32))
        rec.decode_stream(st)
        r = st.result
        self.last_timed = (list(r.tokens), list(r.timestamps), list(getattr(r, "durations", None) or []))
        return self.last_timed

    def after_name(self, audio, before: int, phrase: str) -> Optional[tuple]:
        """``(the words after the wake name, where the name ends in samples)`` for ``audio`` that starts with a fill
        (``before``: its samples), put right like any words; None when the name is not heard there. The caller holds
        the lock."""
        got = after_name(*self._timed(audio), phrase, before / vp.RATE)
        if got is None:
            return None
        text, end = got
        return (hw.put_right(text, self.household, self.names) if hw and text else text), int(end * vp.RATE)

    @staticmethod
    def fill_before(entry: Optional[dict], head) -> Any:
        """What goes in front of a request's audio from its fill (:func:`fill_prefix`): an array (empty when nothing
        is there), None without a fill. Worked out once per fill, so the words so far and the final words agree."""
        import numpy as np
        if entry is None:
            return None
        if entry.get("prefix") is None:
            try:
                entry["prefix"] = fill_prefix(entry["audio"], head).astype(np.float32)
            except Exception as e:
                print(f"wake fill: could not line it up ({type(e).__name__})", flush=True)
                entry["prefix"] = np.zeros(0, dtype=np.float32)
        return entry["prefix"]

    def hear(self, pcm: bytes, rate: int, width: int, channels: int, with_audio: bool = False,
             stopped: str = "", upto: int = 0, fill: Optional[dict] = None) -> tuple:
        """(words, embedding or None, quality) for a spoken command; with ``with_audio``, also its speech
        (trimmed, 16 kHz mono, 16-bit) for :meth:`Heard.add`.

        What followed the request (a TV, after a pause) is dropped first (:func:`find_trim`), so neither the words
        nor the voice embedding are made from it; the quality then also says how long was listened to, why that
        stopped and what was dropped (:func:`listening`).

        ``stopped`` (7 Dec): the turn was ended here and not by Home Assistant. ``complete``: the words up to
        ``upto`` samples were a whole request, so they alone are heard (what arrived while that was asked is
        dropped, and no other pause is looked for); ``limit``: the listening limit was reached.

        ``fill`` (8 Dec, gap-free start): this request's fill from the wake service (:class:`Fills`). Its last seconds
        before Home Assistant's stream go in front, the words are made from the two together and what precedes the end
        of the name is dropped from them (:meth:`after_name`); the voice and the speech measured are from the name's
        end on. The trim and ``upto`` still look at Home Assistant's audio alone. The quality then says how much of
        the command was won back (``filled``, seconds after the name; 0 when nothing was or the name was not heard:
        then the words are made as before, from Home Assistant's audio alone)."""
        import numpy as np
        audio = to_float(pcm, rate, width, channels)
        before = self.fill_before(fill, audio)
        n = len(before) if before is not None else 0
        tv = self.tv_on()                                # 16 Dec: unknown is off, and then nothing below is different
        firm = False
        bounds: List[dict] = []
        with self._lock:                                 # one at a time
            keep, why = len(audio), ""
            if stopped == "complete" and 0 < upto <= len(audio):
                keep = upto
            elif self.trimming():
                try:
                    unlike = self.unlike
                    if tv and self.tv_does("tv_firm_trim"):
                        unlike = _remembered(self.unlike)        # the firm pass may ask what the cautious one did
                    keep, why = find_trim(audio, unlike)
                    if not why and tv and self.tv_does("tv_firm_trim"):
                        keep, why = find_trim(audio, unlike, firm=True)
                        firm = bool(why)
                    if not why and tv and self.tv_does("tv_opening_voice"):
                        keep, why = opening_voice(audio, self.embed)
                except Exception as e:                   # never the request's problem: everything is kept
                    keep, why, firm = len(audio), "", False
                    print(f"could not look for a pause ({type(e).__name__})", flush=True)
            if tv and stopped != "complete" and self.tests.get("tv_front_command", True) is not False:
                try:
                    bounds = find_bounds(audio[:keep])
                except Exception as e:
                    print(f"could not look for a boundary ({type(e).__name__})", flush=True)
            heard = listening(audio, keep, why, stopped)
            if tv:
                heard["tv"] = True
                if firm:
                    heard["firm"] = True
            audio = audio[:keep]
            self.last_timed = None
            got = self.after_name(np.concatenate([before, audio]), n, fill["row"]["phrase"]) if n else None
            front = None
            if got is not None:
                text, cut = got
                spoken = np.concatenate([before, audio])[cut:]
                heard["filled"], heard["fill"] = round(max(0, n - cut) / vp.RATE, 2), "name"
                if bounds:
                    front = _front(bounds, self.last_timed, n / vp.RATE, cut / vp.RATE, text)
            else:
                text, spoken = self.transcribe(audio), audio
                if fill is not None:
                    heard["filled"], heard["fill"] = 0.0, "none"
                if bounds:
                    front = _front(bounds, self.last_timed, 0.0, 0.0, text)
            take = vp.analyse(spoken.tolist())
            emb = self.embed(take.audio) if take.speech >= vp.MIN_HEARD_S else None
        quality = {**take.quality(), **heard, **({"front": front} if front else {})}
        if with_audio:
            return text, emb, quality, to_pcm(take.audio) if take.speech > 0 else None
        return text, emb, quality

    def unlike(self, a, b) -> Optional[float]:
        """How alike the voices in two pieces of audio are (the cosine of their embeddings), for :func:`find_trim`."""
        return vp.cosine(self.embed(a), self.embed(b))

    def words_only(self, pcm: bytes, rate: int, width: int, channels: int, fill: Optional[dict] = None) -> str:
        """Just the words (the wake words' second check, the words so far): no embedding, nothing kept. ``fill``: as
        for :meth:`hear`, so the words so far start as the final words will."""
        import numpy as np
        audio = to_float(pcm, rate, width, channels)
        before = self.fill_before(fill, audio)
        with self._lock:
            if before is not None and len(before):
                got = self.after_name(np.concatenate([before, audio]), len(before), fill["row"]["phrase"])
                if got is not None:
                    return got[0]
            return self.transcribe(audio)

    def from_recording(self, path: str, note: bool = False) -> dict:
        """A recording from Settings: its quality, the embedding of the whole and of each piece.

        ``note`` (5 Dec): a voice note the person sent an agent (gateway/voice_id.py ``note``). Up to
        :data:`NOTE_MAX_S` of it is heard (a recording from Settings: 60 s), the embedding of the whole is the one
        that counts, and the pieces are at most :data:`NOTE_PIECES`, spread evenly over it. Each embedding takes
        the lock on its own, so a command at the house speaker waits for one of them at most, never for the note."""
        if not note:
            take = vp.analyse(decode(path).tolist())
            with self._lock:
                whole = self.embed(take.audio) if take.speech >= 1.0 else None
                parts = [self.embed(p) for p in vp.pieces(take.audio)] if take.speech >= vp.MIN_ENROL_S else []
            return {"quality": take.quality(), "embedding": whole, "pieces": parts}
        take = vp.analyse(decode(path, NOTE_MAX_S).tolist())
        cut = vp.pieces(take.audio) if take.speech >= vp.MIN_ENROL_S else []
        if len(cut) > NOTE_PIECES:
            cut = [cut[round(i * (len(cut) - 1) / (NOTE_PIECES - 1))] for i in range(NOTE_PIECES)]
        whole, parts = None, []
        if take.speech >= 1.0:
            with self._lock:
                whole = self.embed(take.audio)
        for piece in cut:
            with self._lock:
                parts.append(self.embed(piece))
        return {"quality": take.quality(), "embedding": whole, "pieces": parts}

    def cohort(self, channel: str = "phone") -> List[List[float]]:
        """The reference voices (public recordings in the image), made into embeddings once. ``speaker``:
        each clip made to sound like the house speaker (:func:`speaker_like`) and cut into two pieces
        as long as a spoken command (:data:`SPEAKER_PIECE_S`)."""
        if channel not in self._cohorts:
            started, out = time.monotonic(), []
            for i, path in enumerate(sorted(glob.glob(os.path.join(self.cohort_dir, "*.flac")))):
                raw = decode(path)
                if channel == "speaker":
                    clips = [speaker_like(c, seed=i * 2 + k) for k, c in enumerate(command_pieces(raw))]
                else:
                    clips = [raw]
                for c in clips:
                    take = vp.analyse(c.tolist())
                    if take.speech >= (1.0 if channel == "speaker" else 2.0):
                        with self._lock:
                            out.append([round(x, 5) for x in self.embed(take.audio)])
            self._cohorts[channel] = out
            print(f"{len(out)} reference voices ({channel}) ready in {time.monotonic() - started:.1f} s", flush=True)
        return self._cohorts[channel]


def decode(path: str, max_s: float = 60.0):
    """Any recording a browser makes (WebM/Opus, Ogg, MP4/AAC, WAV) or FLAC, as 16 kHz mono floats (PyAV)."""
    import av
    import numpy as np
    out, total = [], 0
    with av.open(path) as f:
        resampler = av.AudioResampler(format="s16", layout="mono", rate=vp.RATE)
        for frame in f.decode(audio=0):
            for r in resampler.resample(frame):
                a = r.to_ndarray().reshape(-1)
                out.append(a)
                total += len(a)
            if total > max_s * vp.RATE:
                break
        for r in resampler.resample(None):
            out.append(r.to_ndarray().reshape(-1))
    a = np.concatenate(out) if out else np.zeros(0, dtype=np.int16)
    return a.astype(np.float32) / 32768.0


def to_float(pcm: bytes, rate: int, width: int, channels: int):
    """Wyoming audio (usually 16 kHz, 16-bit, mono) as 16 kHz mono floats."""
    import numpy as np
    if width != 2:
        raise ValueError("expected 16-bit audio")
    a = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768.0
    if channels > 1:
        a = a.reshape(-1, channels).mean(axis=1)
    if rate != vp.RATE and len(a):
        n = int(len(a) * vp.RATE / rate)
        a = np.interp(np.linspace(0, len(a) - 1, n), np.arange(len(a)), a).astype(np.float32)
    return a


def to_pcm(samples) -> bytes:
    """Floats (-1..1) as 16-bit little-endian PCM."""
    import array
    out = array.array("h", (int(max(-1.0, min(1.0, float(x))) * 32767) for x in samples))
    if sys.byteorder == "big":
        out.byteswap()
    return out.tobytes()


NOTE_MAX_S = 180.0                      # of a voice note: the first three minutes are heard for the voice
NOTE_PIECES = 4                         # and at most this many command-sized pieces of it are embedded
SPEAKER_PIECE_S = 2.0                   # the speaker cohort's pieces: as long as a short spoken command


def command_pieces(a, seconds: float = SPEAKER_PIECE_S, n: int = 2) -> list:
    """Up to ``n`` pieces of ``seconds`` from the start of a clip (skipping its first half second)."""
    size, start = int(seconds * vp.RATE), vp.RATE // 2
    return [a[start + k * size:start + (k + 1) * size] for k in range(n) if start + (k + 1) * size <= len(a)]


def speaker_like(a, seed: int = 0):
    """A clean recording made to sound roughly like the house speaker's far-field microphone: band-limited
    (200 Hz to 3.8 kHz), in a room (a synthetic reverberation of 0.25 to 0.5 s, the direct sound kept) and
    with room noise (pink, 12 to 20 dB below the voice). Deterministic for a seed, so the strictness it sets
    is the same every time the container starts."""
    import numpy as np
    rng = np.random.default_rng(seed)
    a = np.asarray(a, dtype=np.float64)
    n = len(a)
    if n < 160:
        return a.astype(np.float32)
    spec = np.fft.rfft(a)
    f = np.fft.rfftfreq(n, 1 / vp.RATE)
    spec *= 1 / np.sqrt(1 + (200 / np.maximum(f, 1)) ** 4) / np.sqrt(1 + (f / 3800) ** 8)   # smooth band edges
    a = np.fft.irfft(spec, n)
    rt60 = rng.uniform(0.25, 0.5)
    t = np.arange(int(rt60 * vp.RATE)) / vp.RATE
    ir = rng.standard_normal(len(t)) * np.exp(-6.9 * t / rt60) * 0.25
    ir[: int(0.002 * vp.RATE)] = 0
    ir[0] = 1.0
    size = 1 << int(np.ceil(np.log2(n + len(ir))))
    a = np.fft.irfft(np.fft.rfft(a, size) * np.fft.rfft(ir, size), size)[:n]
    white = np.fft.rfft(rng.standard_normal(n))
    pink = np.fft.irfft(white / np.sqrt(np.maximum(np.fft.rfftfreq(n, 1 / vp.RATE), 20)), n)
    level = np.sqrt(np.mean(a ** 2)) + 1e-9
    snr = rng.uniform(12, 20)
    a = a + pink / (np.sqrt(np.mean(pink ** 2)) + 1e-9) * level / (10 ** (snr / 20))
    peak = np.max(np.abs(a)) + 1e-9
    return (a * min(1.0, 0.7 / peak)).astype(np.float32)


# ── Dropping what came after the request ─────────────────────────────────────────────────────

def frame_levels(audio):
    """The level of each 20 ms of ``audio`` (16 kHz floats), in dBFS."""
    import numpy as np
    size = int(vp.RATE * TRIM_FRAME_S)
    n = len(audio) // size
    if n == 0:
        return np.zeros(0)
    frames = np.asarray(audio[:n * size], dtype=np.float64).reshape(n, size)
    return 10 * np.log10(np.mean(frames ** 2, axis=1) + 1e-12)


def _loudest(db, frames: int) -> float:
    """The level of the loudest ``frames`` in a row (their mean power, in dB); -120 when there are too few."""
    import numpy as np
    if len(db) < frames:
        return -120.0
    power = np.concatenate(([0.0], np.cumsum(10 ** (np.asarray(db) / 10))))
    return float(10 * np.log10(np.max(power[frames:] - power[:-frames]) / frames + 1e-12))


class Pauses:
    """Finds the pauses in a run of 20 ms levels (:func:`frame_levels`), one level at a time, so the same rule serves
    a whole recording (:func:`find_trim`) and audio still arriving (:class:`Turn`). A pause is ``pause_s`` of levels
    at least :data:`TRIM_PAUSE_DROP_DB` under the loud level (the 90th percentile) of what came before it, once
    there has been :data:`TRIM_MIN_SPEECH_S` of sound near that level above :data:`TRIM_SPEECH_FLOOR_DB`."""

    def __init__(self, pause_s: float = TRIM_PAUSE_S, drop_db: float = TRIM_PAUSE_DROP_DB):
        self.pause = round(pause_s / TRIM_FRAME_S)
        self.drop_db = drop_db
        self.before: List[float] = []            # the levels so far, sorted, without the pauses
        self.run = 0                             # quiet levels in a row
        self.loud = -120.0                       # the loud level when the last level was looked at

    def step(self, level: float) -> bool:
        """True when this level makes the quiet run exactly a pause long (once per pause)."""
        import bisect
        before = self.before
        loud = self.loud = before[int(len(before) * 0.9)] if before else -120.0
        near = len(before) - bisect.bisect_left(before, loud - self.drop_db)
        if (loud < TRIM_SPEECH_FLOOR_DB or near < TRIM_MIN_SPEECH_S / TRIM_FRAME_S
                or level >= loud - self.drop_db):
            bisect.insort(before, level)
            self.run = 0
            return False
        self.run += 1
        return self.run == self.pause


class Turn:
    """One turn's audio as it arrives (16 kHz, 16-bit, mono), for ending it here: where the pauses are, and whether
    the listening limit was reached. Levels only; the caller keeps the audio."""

    def __init__(self, tries: int = END_TRIES, pause_s: float = END_PAUSE_S, limit_s: float = 0.0):
        self.tries, self.limit_s = tries, limit_s
        self._watch = Pauses(pause_s)
        self._left = b""                         # less than one 20 ms frame, waiting for the rest of it
        self._frames = 0

    def add(self, pcm: bytes) -> Optional[int]:
        """More audio. When a pause has just been found and a try is left: how many samples from the start hold
        the request so far (to the pause and :data:`TRIM_KEEP_AFTER_S` into it); else None."""
        import numpy as np
        size = int(vp.RATE * TRIM_FRAME_S)
        data = self._left + pcm
        n = len(data) // (2 * size)
        self._left = data[n * 2 * size:]
        found = None
        if n:
            levels = frame_levels(np.frombuffer(data[:n * 2 * size], dtype="<i2").astype(np.float32) / 32768.0)
            for level in levels.tolist():
                self._frames += 1
                if self._watch.step(level):
                    start = self._frames - self._watch.pause
                    found = (start + min(self._watch.pause, round(TRIM_KEEP_AFTER_S / TRIM_FRAME_S))) * size
        if found is None or self.tries <= 0:
            return None
        self.tries -= 1
        return found

    @property
    def seconds(self) -> float:
        return self._frames * TRIM_FRAME_S

    def over(self) -> bool:
        """The listening limit was reached (never when there is none)."""
        return bool(self.limit_s) and self.seconds >= self.limit_s


def find_trim(audio, unlike: Optional[Callable[[Any, Any], Optional[float]]] = None, firm: bool = False) -> tuple:
    """``(samples to keep, why)``: where what follows the request starts, and why it is dropped (``quieter`` or
    ``other_voice``); ``(len(audio), "")`` when everything is kept.

    Each pause in turn (:data:`TRIM_PAUSE_S` at least :data:`TRIM_PAUSE_DROP_DB` under the loud level of what came
    before it) is asked one question: is everything after it clearly not the person going on? Yes when it never
    comes back within :data:`TRIM_QUIETER_DB` of the request (``quieter``), or when it is a little quieter and
    ``unlike`` (the likeness of the voices in two pieces of audio, None when it cannot tell) says it is another
    voice (``other_voice``). Otherwise that pause was the person's own, and the next one is asked. Levels and
    voices only, no words: the same in any language.

    ``firm`` (16 Dec, the speaker's TV is known to be on): the same questions with the ``TV_…`` values, which
    drop more and are less careful of a soft voice going on."""
    pause_s, drop_db, quieter_db, min_tail_s, tries = (
        (TV_PAUSE_S, TV_PAUSE_DROP_DB, TV_QUIETER_DB, TV_MIN_TAIL_S, TV_VOICE_TRIES) if firm else
        (TRIM_PAUSE_S, TRIM_PAUSE_DROP_DB, TRIM_QUIETER_DB, TRIM_MIN_TAIL_S, TRIM_VOICE_TRIES))
    db = frame_levels(audio)
    per_s = 1 / TRIM_FRAME_S
    pause, peak = round(pause_s * per_s), round(TRIM_TAIL_PEAK_S * per_s)
    size = int(vp.RATE * TRIM_FRAME_S)
    watch = Pauses(pause_s, drop_db)
    compared = 0
    for i, level in enumerate(db.tolist()):
        if not watch.step(level):
            continue
        loud = watch.loud
        start, rest = i + 1 - pause, db[i + 1:]
        if len(rest) < min_tail_s * per_s:
            break                                # the end: only Home Assistant's own wait is left
        keep = (start + round(TRIM_KEEP_AFTER_S * per_s)) * size
        rest_loud = _loudest(rest, peak)
        if rest_loud <= loud - quieter_db:
            return keep, "quieter"
        if unlike is not None and compared < tries and rest_loud <= loud - TRIM_VOICE_QUIETER_DB:
            span = int(TRIM_VOICE_SPAN_S * vp.RATE)
            head, tail = audio[max(0, start * size - span):start * size], audio[(i + 1) * size:(i + 1) * size + span]
            if min(_sounding(head, loud), _sounding(tail, loud)) >= TRIM_VOICE_MIN_S:
                compared += 1
                score = unlike(head, tail)
                if score is not None and score < TRIM_VOICE_UNLIKE:
                    return keep, "other_voice"
    return len(audio), ""


def _remembered(unlike: Callable[[Any, Any], Optional[float]]) -> Callable[[Any, Any], Optional[float]]:
    """``unlike`` that does not repeat a comparison of the same two pieces of one recording (views of it, so the same
    place and length): the firm pass asks what the cautious one already did."""
    seen: Dict[tuple, Optional[float]] = {}

    def ptr(a: Any) -> tuple:
        try:
            return (a.__array_interface__["data"][0], len(a))
        except Exception:
            return (id(a), len(a))

    def ask(a: Any, b: Any) -> Optional[float]:
        key = ptr(a) + ptr(b)
        if key not in seen:
            seen[key] = unlike(a, b)
        return seen[key]
    return ask


def _front(bounds: List[dict], timed: Any, offset_s: float, name_end_s: float, text: str) -> Optional[dict]:
    try:
        return front_words(bounds, timed, offset_s, name_end_s, text)
    except Exception:
        return None


def find_bounds(audio) -> List[dict]:
    """Where the level falls and stays down in ``audio`` (16 Dec, a command at the front of the sentence): up to
    :data:`FRONT_MAX` of ``{"start", "gap", "drop"}`` (seconds from the start of ``audio``: where the level falls; ``gap``:
    how long it stays down, the whole of a quieter TV; ``drop``: dB the rest's loud level (90th percentile) is under the
    request's). A pause, or a
    persistent drop in loudness: both are a run of :data:`FRONT_PAUSE_S` at least :data:`FRONT_DROP_DB` under the loud
    level so far. Measures only; nothing is cut here and what the bounds mean is for the caller to judge."""
    import numpy as np
    db = frame_levels(audio)
    per_s = 1 / TRIM_FRAME_S
    watch = Pauses(FRONT_PAUSE_S, FRONT_DROP_DB)
    out: List[dict] = []
    for i, level in enumerate(db.tolist()):
        if not watch.step(level):
            continue
        loud = watch.loud
        start, rest = i + 1 - watch.pause, db[i + 1:]
        if len(rest) < FRONT_MIN_REST_S * per_s:
            break
        end = i + 1
        while end < len(db) and db[end] < loud - FRONT_DROP_DB:
            end += 1
        out.append({"start": round(start / per_s, 2), "gap": round((end - start) / per_s, 2),
                    "drop": round(loud - float(np.percentile(rest, 90)), 1)})
        if len(out) >= FRONT_MAX:
            break
    return out


def front_words(bounds: List[dict], timed: Any, offset_s: float, name_end_s: float, text: str) -> Optional[dict]:
    """The bounds (:func:`find_bounds`) as word counts: ``{"n": words in all, "bounds": [{"words", "gap", "drop"}]}``.
    ``timed``: Parakeet's tokens, start times and durations for the audio the ``text`` was made from; ``offset_s``:
    where the bounds' audio starts in it; ``name_end_s``: where the name ends (the words are those after). None when
    the words counted from the tokens are not the words of ``text`` (a correction changed them), or no bound falls
    between two words: then nothing is claimed. Numbers only."""
    if not bounds or not timed:
        return None
    words = [w for w in words_of(*timed) if w[1] >= name_end_s - 0.05]
    if not words or len(words) != len(str(text).split()):
        return None
    out = []
    for b in bounds:
        t = offset_s + b["start"]
        n = sum(1 for w in words if w[1] < t)
        if 0 < n < len(words) and words[n - 1][2] <= t + 0.15:           # the last word before it ends where the level falls
            out.append({"words": n, "gap": b["gap"], "drop": b["drop"]})
    return {"n": len(words), "bounds": out} if out else None


def opening_voice(audio, embed: Callable[[Any], Any]) -> tuple:
    """``(samples to keep, why)`` as :func:`find_trim`, ``why`` being ``opening_voice`` (16 Dec, TV on): the first
    :data:`OPEN_REF_S` after the name are the reference voice, and later stretches (:data:`OPEN_WIN_S` each, at most
    :data:`OPEN_WINDOWS`) that are clearly another voice (:data:`OPEN_UNLIKE`, :data:`OPEN_NEED` in a row) are dropped,
    with no pause in loudness needed. The cut is at the quietest moment of the first of them when that is a clear gap, else at its
    end (:func:`_snap`): the request's own last words are never clipped.
    Nothing is dropped when the reference or a stretch has too little sound to tell (:data:`OPEN_MIN_S`,
    :data:`OPEN_MIN_WIN_S`), or ``embed`` fails. Never says who it is: only that two stretches are alike or not."""
    import numpy as np
    rate = vp.RATE
    ref = audio[:int(OPEN_REF_S * rate)]
    if len(ref) < int(OPEN_MIN_S * rate):
        return len(audio), ""
    db = frame_levels(ref)
    loud = float(np.percentile(db, 90)) if len(db) else -120.0
    if loud < TRIM_SPEECH_FLOOR_DB or _sounding(ref, loud) < OPEN_MIN_S:
        return len(audio), ""
    try:
        e_ref = embed(ref)
        lows: List[int] = []
        looked, pos, win = 0, len(ref), int(OPEN_WIN_S * rate)
        while looked < OPEN_WINDOWS and pos + int(OPEN_MIN_WIN_S * rate) <= len(audio):
            piece = audio[pos:pos + win]
            if _sounding(piece, loud) < OPEN_MIN_WIN_S:
                lows = []                        # too little sound to judge: it breaks the run
            else:
                looked += 1
                score = vp.cosine(e_ref, embed(piece))
                if score is not None and score < OPEN_UNLIKE:
                    lows.append(pos)
                    if len(lows) >= OPEN_NEED:
                        return _snap(audio, lows[0], lows[0] + win), "opening_voice"
                else:
                    lows = []
            pos += win
    except Exception:
        return len(audio), ""
    return len(audio), ""


def _snap(audio, lo: int, hi: int) -> int:
    """Where to cut inside ``audio[lo:hi]``, the first stretch found to be another voice, which may begin with the end of
    the request: the quietest 60 ms of it when that is a clear gap (6 dB under the stretch's median level), else its end,
    so the request's last words are never clipped (the price: up to :data:`OPEN_WIN_S` of the other voice is kept)."""
    import numpy as np
    size = int(vp.RATE * TRIM_FRAME_S)
    db = frame_levels(audio[lo:hi])
    if len(db) < 3:
        return hi
    sums = np.convolve(db, np.ones(3) / 3, mode="valid")
    low = int(np.argmin(sums))
    if float(np.median(db)) - float(sums[low]) < OPEN_GAP_DB:
        return hi
    return lo + (low + 1) * size


def _sounding(piece, loud: float) -> float:
    """Seconds of ``piece`` that are sound and not the room: within 20 dB of the request's loud level."""
    return float((frame_levels(piece) >= loud - 2 * TRIM_PAUSE_DROP_DB).sum()) * TRIM_FRAME_S


def listening(audio, keep: int, why: str, stopped: str = "") -> dict:
    """What the request's record says of the listening (gateway/request_record.py): numbers and fixed words.
    ``stopped``: ``complete`` or ``limit`` when the turn was ended here (:class:`Turn`); otherwise it is worked out
    from the length, as Home Assistant does not say why it stopped."""
    listened = len(audio) / vp.RATE
    if stopped not in ("complete", "limit"):
        stopped = "limit" if listened >= LISTEN_LIMIT_S else "pause"
    return {"listened": round(listened, 1), "stopped": stopped,
            "trimmed": round((len(audio) - keep) / vp.RATE, 1), **({"why": why} if why and keep < len(audio) else {})}


# ── Gap-free start: the audio around a wake (8 Dec) ──────────────────────────────────────────
# Home Assistant streams the speaker to the wake word service until it reads the Detection, then starts the speech to
# text stream with the chunk after it (homeassistant/components/wyoming/wake_word.py ``queued_audio``; the pipeline's
# own buffer, ``audio_seconds_to_buffer``, is 0 for every satellite). The spotter fires 0.3-0.7 s after the name ends,
# so whatever followed the name in that time never came here.

#: The switch's default here, before the dashboard has sent the switches (gateway/speaker_tests.py ``gap_free_start``).
FILL_DEFAULT = True


class Fills:
    """The audio around the last few wakes, as the wake word service sent it (16 kHz floats): in memory only, each
    taken once (:meth:`take`) by the request whose stream started just after it, none kept past :data:`FILL_KEEP_S`.
    Wyoming does not say which speaker a stream is from, so the match is by time, as for the agent called
    (gateway/wake_host.py)."""

    def __init__(self) -> None:
        self._rows: List[dict] = []
        self._lock = threading.Lock()

    def _drop_old(self, now: float) -> None:
        self._rows = [e for e in self._rows if now - e["got"] <= FILL_KEEP_S][-FILL_HELD:]

    def add(self, row: Mapping[str, Any], audio, now: Optional[float] = None) -> dict:
        """``row``: ``{"at": the wake (epoch s), "phrase", "detected": seconds into the audio}``."""
        now = time.time() if now is None else now
        entry = {"row": dict(row), "at": float(row["at"]), "audio": audio, "got": now, "prefix": None}
        with self._lock:
            self._drop_old(now)
            self._rows.append(entry)
            self._drop_old(now)
        return entry

    def take(self, started: float, now: Optional[float] = None) -> Optional[dict]:
        """The fill of the wake a stream that started at ``started`` (epoch s) follows: the newest one from at most
        :data:`FILL_FRESH_S` before it (or :data:`FILL_EARLY_S` after); it is then gone from here."""
        now = time.time() if now is None else now
        with self._lock:
            self._drop_old(now)
            near = [e for e in self._rows if -FILL_EARLY_S <= started - e["at"] <= FILL_FRESH_S]
            if not near:
                return None
            entry = max(near, key=lambda e: e["at"])
            self._rows.remove(entry)
            return entry

    def __len__(self) -> int:
        return len(self._rows)


def _plain(word: str) -> str:
    """A word as letters only, lower case, no accents ("Zoé," -> "zoe")."""
    import unicodedata
    t = unicodedata.normalize("NFKD", str(word or ""))
    return "".join(c for c in t if c.isalpha() and not unicodedata.combining(c)).lower()


def _sound(word: str) -> str:
    """Roughly as it sounds: "ph" as "f", doubled letters as one (as gateway/wake.py ``sound``)."""
    import re
    return re.sub(r"(.)\1+", r"\1", word.replace("ph", "f"))


def _edits(a: str, b: str) -> int:
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def like_name(heard: str, name: str) -> bool:
    """Whether a heard word (or words run together) is the wake name as Parakeet may write it: the same sound, or for
    a name of 5 letters or more one sound off ("Alexia", "Elexa", "Lexa", "Alex") or a final "er" or "or" for "a" ("Alexer", "Alexor")."""
    h, n = _sound(_plain(heard)), _sound(_plain(name))
    if not h or not n:
        return False
    if h == n:
        return True
    if len(n) < 5:
        return False
    if h[-2:] in ("er", "or", "ar") and n.endswith("a"):
        h = h[:-2] + "a"
    return _edits(h, n) <= 1


_PUNCT = set(".,!?;:…\"«»¿¡-")


def words_of(tokens: List[str], starts: List[float], durations: Optional[List[float]] = None) -> List[tuple]:
    """Parakeet's tokens as words with times, ``[(word, start s, end s, its last token's index)]``. A token starting
    with a space (or sentencepiece's "▁") starts a word; punctuation ends one. A token ends after its duration (TDT
    models give one), else where the next token starts."""
    out: List[list] = []
    open_word = False
    n = min(len(tokens), len(starts))
    for i in range(n):
        tok = str(tokens[i])
        text = tok.replace("▁", " ").strip()
        start = float(starts[i])
        if durations and i < len(durations) and float(durations[i]) > 0:
            end = start + float(durations[i])
        else:
            end = float(starts[i + 1]) if i + 1 < n else start + 0.08
        if not text or all(c in _PUNCT for c in text):
            open_word = False
            continue
        if tok[:1] in (" ", "▁") or not open_word:
            out.append([text, start, end, i])
            open_word = True
        else:
            out[-1][0] += text
            out[-1][2], out[-1][3] = end, i
    return [tuple(w) for w in out]


def find_name(words: List[tuple], phrase: str, before_s: float) -> Optional[int]:
    """The index in ``words`` (:func:`words_of`) of the last word of the wake name's LAST appearance that starts
    before ``before_s`` (where Home Assistant's own stream begins: the name was said before it), so the words kept
    never hold it again. The name is the phrase less a call ("Hey Juno" -> "juno"), heard as one word or as two or
    three run together ("a lexa"). None when it is not there."""
    target = [w for w in (_plain(x) for x in str(phrase or "").split()) if w]
    name = "".join([w for w in target if w not in FILL_CALLS] or target)
    if not name:
        return None
    plain = [_plain(w[0]) for w in words]
    last = None
    for i in range(len(words)):
        if float(words[i][1]) >= before_s:
            break
        for k in (1, 2, 3):
            if i + k <= len(words) and like_name("".join(plain[i:i + k]), name):
                last = i + k - 1
                break
    return last


def after_name(tokens: List[str], starts: List[float], durations: Optional[List[float]], phrase: str,
               before_s: float) -> Optional[tuple]:
    """``(the words after the wake name, the name's end in seconds)`` from Parakeet's tokens (:func:`find_name`):
    the tokens after it as written, the punctuation that followed the name dropped and the first letter a capital
    ("Alexa, turn on the balcony." -> "Turn on the balcony."). None when the name is not there."""
    words = words_of(tokens, starts, durations)
    at = find_name(words, phrase, before_s)
    if at is None:
        return None
    last = words[at][3]
    rest = "".join(str(t).replace("▁", " ") for t in tokens[last + 1:]).strip()
    rest = rest.lstrip("".join(_PUNCT) + " ")
    return (rest[:1].upper() + rest[1:]), float(words[at][2])


def find_overlap(fill, head) -> Optional[int]:
    """Where the start of Home Assistant's stream (``head``, its first :data:`FILL_ALIGN_S`) is in ``fill``: the
    sample it starts at, or None when it is not there (or too quiet to tell). By normalised cross-correlation (FFT),
    over the part that overlaps, which may be shorter than ``head`` at the fill's end (at least
    :data:`FILL_MIN_OVERLAP_S`). The two are the same digital stream, so a real overlap scores about 1.0."""
    import numpy as np
    f = np.asarray(fill, dtype=np.float64)
    h = np.asarray(head, dtype=np.float64)[:int(FILL_ALIGN_S * vp.RATE)]
    n, m, low = len(h), len(f), int(FILL_MIN_OVERLAP_S * vp.RATE)
    if n < low or m < low:
        return None
    floor = 10 ** (FILL_QUIET_DB / 10)
    if float(np.mean(h * h)) < floor:
        return None
    size = 1 << int(np.ceil(np.log2(n + m)))
    corr = np.fft.irfft(np.fft.rfft(f, size) * np.conj(np.fft.rfft(h, size)), size)[:m]
    cf = np.concatenate(([0.0], np.cumsum(f * f)))
    ch = np.concatenate(([0.0], np.cumsum(h * h)))
    j = np.arange(m)
    overlap = np.minimum(n, m - j)
    ef, eh = cf[j + overlap] - cf[j], ch[overlap]
    score = corr / np.sqrt(ef * eh + 1e-20)
    score[(overlap < low) | (eh < floor * overlap) | (ef < floor * overlap)] = -1.0
    best = int(np.argmax(score))
    return best if score[best] >= FILL_MATCH else None


def fill_prefix(fill, head):
    """What goes in front of Home Assistant's stream: the last :data:`FILL_TAKE_S` of the fill before the point where
    the stream starts in it (:func:`find_overlap`), or before the fill's end when the stream is not in it (they then
    follow on). So nothing is heard twice, and the name is in it to be found."""
    j = find_overlap(fill, head)
    stop = len(fill) if j is None else j
    return fill[max(0, stop - int(FILL_TAKE_S * vp.RATE)):stop]


# ── Wyoming: speech in, words out ────────────────────────────────────────────────────────────

def info_event():
    from wyoming.info import AsrModel, AsrProgram, Attribution, Info
    nvidia = Attribution(name="NVIDIA, k2-fsa", url="https://github.com/k2-fsa/sherpa-onnx")
    return Info(asr=[AsrProgram(name="logos", description="Logos: speech to text, and who said it",
                                attribution=Attribution(name="Logos", url="https://github.com/GregsGreyCode/Logos"),
                                installed=True, version="1",
                                models=[AsrModel(name="parakeet-tdt-0.6b-v3", description="Parakeet TDT 0.6B v3 (English, French)",
                                                 attribution=nvidia, installed=True, version=None, languages=["en", "fr"])])]).event()


def make_handler(ears: Ears, heard: Heard):
    import asyncio
    from wyoming.asr import Transcribe, Transcript
    from wyoming.audio import AudioChunk, AudioStart, AudioStop
    from wyoming.event import Event
    from wyoming.info import Describe
    from wyoming.ping import Ping, Pong
    from wyoming.server import AsyncEventHandler

    info = info_event()

    class Handler(AsyncEventHandler):
        def __init__(self, *a, **kw):
            super().__init__(*a, **kw)
            self.pcm = bytearray()
            self.fmt = (vp.RATE, 2, 1)
            self.check = False                            # the wake words' second check (gateway/wake.py)
            # Ending the turn here (7 Dec): only for a client that said it reads while it sends, and only when
            # switched on (STT_END=1) or a listening limit is set (STT_LISTEN_MAX_S).
            self.reads = False
            self.turn: Optional[Turn] = None
            self.asking = None                            # the words so far being made (one at a time)
            self.sent: set = set()                        # the "samples" of each logos-heard sent
            self.ended = ("", 0)                          # (why, samples) the client ended the turn with
            self.limited = False                          # logos-stop was sent
            self.tail_ok = False                          # the client reads logos-tail (16 Dec, speaker test tv_end)
            self.tail: Any = None                         # gateway/stt_tail.py TailWatch, while one is kept
            self.tails: list = []                         # (samples, seconds) the watch found, not yet sent
            self.tailed: set = set()                      # the "samples" of each logos-tail sent
            self.started = 0.0                            # when this request's audio started (epoch s), for its fill
            self.fill: Optional[dict] = None              # its fill from the wake service (gap-free start, 8 Dec)
            self.fill_looked = False

        def _fill(self) -> Optional[dict]:
            """This request's fill (:class:`Fills`), taken once, when first needed: by then the wake service has sent
            it (it sends as soon as its stream stops, a few ms after the wake). Never for the second check."""
            if not self.fill_looked:
                self.fill_looked = True
                if not self.check and self.fmt == (vp.RATE, 2, 1) and ears.filling():
                    self.fill = ears.fills.take(self.started)
            return self.fill

        def _got_fill(self, event) -> None:
            """The audio around a wake, from the wake service (``logos-wake-fill``): kept in memory for the request
            that follows (:class:`Fills`). Refused without the key."""
            data = event.data if isinstance(event.data, Mapping) else {}
            given = str(data.get("key") or "")
            if not ears.fill_key or not hmac.compare_digest(given.encode(), ears.fill_key.encode()):
                print("wake fill: refused (not from the wake service)", flush=True)
                return
            if not ears.filling():
                return                                    # switched off: dropped as it came
            pcm = event.payload or b""
            try:
                at, detected = float(data["at"]), int(data.get("detected") or 0)
                rate = int(data.get("rate") or vp.RATE)
            except (KeyError, TypeError, ValueError):
                return
            if rate != vp.RATE or not pcm or len(pcm) > FILL_MAX_IN_S * vp.RATE * 2:
                return
            ears.fills.add({"at": at, "phrase": str(data.get("phrase") or "")[:80], "detected": detected / vp.RATE},
                           to_float(pcm, vp.RATE, 2, 1))

        async def _so_far(self, pcm: bytes, samples: int, fill: Optional[dict] = None) -> None:
            """The words so far, to the client (never logged, nothing kept, no voice sample). ``fill``: the request's
            fill from the wake (gap-free start), so the words so far have the start of the command too; the pauses
            are still found in Home Assistant's audio alone, and ``samples`` counts its samples."""
            started = time.monotonic()
            try:
                text = await asyncio.to_thread(ears.words_only, pcm, *self.fmt, fill)
            except Exception as e:
                print(f"at a pause: could not transcribe ({type(e).__name__})", flush=True)
                return
            if text:
                self.sent.add(samples)
                await self.write_event(Event(HEARD_EVENT, {"text": text, "samples": samples}))
            print(f"at a pause: {samples / vp.RATE:.1f} s so far in {time.monotonic() - started:.2f} s", flush=True)

        async def _tail_events(self, pcm: bytes) -> None:
            """A pause that has stayed clearly quiet since (speaker test ``tv_end``): told to the client, once, and only
            for a pause whose words so far were sent (the client needs them to ask; the end is then made from them)."""
            try:
                self.tails += self.tail.add(pcm)
            except Exception as e:
                print(f"tail: could not look ({type(e).__name__})", flush=True)
                self.tail = None
                return
            for found in list(self.tails):
                samples, quiet = found
                if samples in self.sent:
                    self.tails.remove(found)
                    self.tailed.add(samples)
                    await self.write_event(Event(TAIL_EVENT, {"samples": samples, "quiet": round(quiet, 2)}))
                elif self.asking is None or self.asking.done():
                    self.tails.remove(found)              # no words were made for that pause: nothing to ask about

        async def handle_event(self, event) -> bool:
            if Describe.is_type(event.type):
                await self.write_event(info)
                return True
            if Ping.is_type(event.type):
                await self.write_event(Pong().event())
                return True
            if event.type == STREAM_EVENT:
                self.reads = True
                self.tail_ok = bool((event.data or {}).get("tail"))
                return True
            if event.type == FILL_EVENT:
                self._got_fill(event)
                return False                              # one fill per connection
            if event.type == END_EVENT:
                data = event.data or {}
                try:
                    self.ended = (str(data.get("why") or ""), int(data.get("samples") or 0))
                except (TypeError, ValueError):
                    self.ended = ("", 0)
                return True
            if Transcribe.is_type(event.type):
                # The model hears the language itself. The wake words' second check names itself: words only,
                # nothing kept, no voice sample (it never reaches the voice prints).
                self.check = Transcribe.from_event(event).name == CHECK_NAME
                return True
            if AudioStart.is_type(event.type):
                s = AudioStart.from_event(event)
                self.pcm, self.fmt = bytearray(), (s.rate, s.width, s.channels)
                self.turn, self.sent, self.ended, self.limited = None, set(), ("", 0), False
                self.tail, self.tails, self.tailed = None, [], set()
                self.started, self.fill, self.fill_looked = time.time(), None, False
                ending = ears.ending()
                tailing = self.tail_ok and ears.tailing()
                if self.reads and not self.check and self.fmt == (vp.RATE, 2, 1) and (ending or tailing or ears.limit_s):
                    self.turn = Turn(tries=END_TRIES if (ending or tailing) else 0, limit_s=ears.limit_s)
                    if tailing:
                        self.tail = stt_tail.TailWatch(Pauses(END_PAUSE_S), TRIM_FRAME_S, TRIM_KEEP_AFTER_S, TRIM_QUIETER_DB)
                return True
            if AudioChunk.is_type(event.type):
                c = AudioChunk.from_event(event)
                if len(self.pcm) < MAX_AUDIO_S * c.rate * c.width * c.channels:
                    self.pcm += c.audio
                if self.turn is not None:
                    upto = self.turn.add(c.audio)
                    if upto and (self.asking is None or self.asking.done()):
                        self.asking = asyncio.ensure_future(self._so_far(bytes(self.pcm[:upto * 2]), upto, self._fill()))
                    if self.tail is not None:
                        await self._tail_events(c.audio)
                    if not self.limited and self.turn.over():
                        self.limited = True
                        await self.write_event(Event(STOP_EVENT, {"why": "limit"}))
                return True
            if AudioStop.is_type(event.type):
                started = time.monotonic()
                pcm, self.pcm = bytes(self.pcm), bytearray()
                if self.asking is not None and not self.asking.done():
                    self.asking.cancel()                  # too late to matter: nothing more is sent before the words
                # Ended here: by the client for words this server sent it (never a length of its own choosing), or
                # at the listening limit.
                why, upto = self.ended
                stopped = ("complete" if why == "complete" and upto in self.sent else "limit" if self.limited else "")
                tv = why == "tv_quiet" and upto in self.sent and upto in self.tailed     # 16 Dec: ended on the TV rule
                if tv:
                    stopped = "complete"                  # the words are made as for a whole request; the record says why
                if self.check:
                    try:
                        text = await asyncio.to_thread(ears.words_only, pcm, *self.fmt)
                    except Exception as e:
                        print(f"wake check: could not transcribe ({type(e).__name__})", flush=True)
                        text = ""
                    await self.write_event(Transcript(text=text).event())
                    print(f"wake check: {len(pcm) / max(1, self.fmt[0] * self.fmt[1] * self.fmt[2]):.1f} s "
                          f"in {time.monotonic() - started:.2f} s", flush=True)
                    return False
                speech = None
                fill = self._fill()
                try:
                    if heard.keep_audio:
                        text, emb, q, speech = await asyncio.to_thread(ears.hear, pcm, *self.fmt, True, stopped, upto,
                                                                       fill)
                    else:
                        text, emb, q = await asyncio.to_thread(ears.hear, pcm, *self.fmt, False, stopped, upto, fill)
                except Exception as e:
                    print(f"could not transcribe ({type(e).__name__})", flush=True)
                    text, emb, q = "", None, {}
                if tv and q.get("listened"):
                    q["stopped"] = "tv_quiet"
                if text:
                    heard.add(text, emb, q, audio=speech)
                seconds = len(pcm) / max(1, self.fmt[0] * self.fmt[1] * self.fmt[2])
                unclear = not text and float(q.get("speech") or 0) >= UNCLEAR_SPEECH_S
                if unclear and ears.capturing():          # speaker test "unclear_capture" (7 Dec)
                    keep_clip(pcm, self.fmt, {**q, "seconds": round(seconds, 2), "stopped": stopped})
                await self.write_event(Transcript(text=text or (UNCLEAR if unclear else NOTHING_HEARD),
                                                  language="en").event())
                if ears.recording():                      # speaker test "record_commands" (31 Dec), after the answer
                    await asyncio.to_thread(keep_recording, pcm, self.fmt, fill, text, {**q, "stopped": q.get("stopped") or stopped})
                dropped = f", the last {q['trimmed']} s dropped: {q.get('why')}" if q.get("trimmed") else ""
                ended = {"complete": ", ended here: a whole request", "limit": ", ended here: the limit"}.get(stopped, "")
                ended = ", ended here: quiet after the request" if tv else ended
                # 8 Dec: the start of the command won back from the wake's audio (gap-free start); never the words
                filled = (f" +{q['filled']:.1f} s from the wake" if q.get("fill") == "name" else
                          " (the wake's audio had no name in it)" if q.get("fill") == "none" else "")
                print(f"heard {seconds:.1f} s{filled} ({q.get('speech', 0)} s of speech{dropped}{ended}) in "
                      f"{time.monotonic() - started:.2f} s", flush=True)
                return False                              # one command per connection, as Home Assistant expects
            return True

    return Handler


# ── Unclear speech, kept while the speaker test is on (7 Dec) ────────────────────────────────

def keep_recording(pcm: bytes, fmt: tuple, fill: Optional[dict], text: str, row: Mapping[str, Any],
                   folder: str = REC_DIR) -> Optional[str]:
    """One whole command (speaker test ``record_commands``, 31 Dec): all Home Assistant sent, nothing dropped, with the wake
    service's audio of the name in front when there was some (``lead``: its seconds), and the words made of it. Never
    raises; never logs a word."""
    lead = 0.0
    try:
        before = Ears.fill_before(fill, to_float(pcm, *fmt)) if fill is not None and tuple(fmt) == (vp.RATE, 2, 1) else None
        if before is not None and len(before):
            pcm, lead = to_pcm(before) + pcm, len(before) / vp.RATE
    except Exception as e:
        print(f"recording: without the wake's audio ({type(e).__name__})", flush=True)
    seconds = len(pcm) / max(1, fmt[0] * fmt[1] * fmt[2])
    return keep_clip(pcm, fmt, {**row, "heard": text, "lead": round(lead, 2), "seconds": round(seconds, 2)}, folder,
                     most=REC_MAX, what="command recorded")


def drop_old(folder: str, age_s: float, now: Optional[float] = None) -> int:
    """The kept clips older than ``age_s`` deleted; how many."""
    now = time.time() if now is None else now
    return sum(drop_clip(c["id"], folder) for c in clip_list(folder) if now - c["t"] > age_s)


def keep_clip(pcm: bytes, fmt: tuple, row: Mapping[str, Any], folder: str = CLIPS_DIR, *, most: int = CLIPS_MAX,
              what: str = "unclear speech") -> Optional[str]:
    """Unclear speech (no words made of it) as a .wav, and what was measured in it (seconds, speech, levels, what was
    trimmed; no words, there were none, except for a recorded command: :func:`keep_recording`), in :data:`CLIPS_DIR`. At most :data:`CLIPS_MAX`. Never raises."""
    import wave
    try:
        os.makedirs(folder, mode=0o700, exist_ok=True)
        now = time.time()
        stem = time.strftime("%H%M%S", time.localtime(now)) + f"-{int((now % 1) * 1000):03d}"
        rate, width, channels = fmt
        with wave.open(os.path.join(folder, stem + ".wav"), "wb") as w:
            w.setnchannels(channels); w.setsampwidth(width); w.setframerate(rate); w.writeframes(pcm)
        with open(os.path.join(folder, stem + ".json"), "w") as f:
            json.dump({k: v for k, v in row.items() if isinstance(v, (int, float, str, bool, type(None)))}, f)
        for n in sorted(n for n in os.listdir(folder) if n.endswith(".wav"))[:-most]:
            for ext in (".wav", ".json"):
                try:
                    os.remove(os.path.join(folder, n[:-4] + ext))
                except OSError:
                    pass
        print(f"{what}: clip {stem} kept", flush=True)
        return stem
    except (OSError, ValueError, TypeError) as e:
        print(f"{what}: could not keep a clip ({type(e).__name__})", flush=True)
        return None


def clip_count(folder: str = CLIPS_DIR) -> int:
    try:
        return sum(1 for n in os.listdir(folder) if n.endswith(".wav"))
    except OSError:
        return 0


def clip_list(folder: str = CLIPS_DIR) -> list:
    """The kept clips, newest first (13 Dec, to listen to on Settings › Speaker › Tests): each clip's id (its stem),
    when (epoch s) and what was measured in it (a recorded command: its words too)."""
    out = []
    try:
        names = sorted((n for n in os.listdir(folder) if n.endswith(".wav")), reverse=True)
    except OSError:
        return out
    for n in names:
        stem = n[:-4]
        try:
            t = os.stat(os.path.join(folder, n)).st_mtime
        except OSError:
            continue
        try:
            with open(os.path.join(folder, stem + ".json")) as f:
                meta = json.load(f)
        except (OSError, ValueError):
            meta = {}
        meta = meta if isinstance(meta, dict) else {}
        out.append({**{k: v for k, v in meta.items() if isinstance(v, (int, float, str, bool, type(None)))}, "id": stem, "t": t})
    return out


def clip_stem(stem: str) -> bool:
    """A kept clip's id as keep_clip makes it ("143005-120"), nothing else (no path)."""
    import re
    return bool(re.fullmatch(r"\d{6}-\d{3}", stem or ""))


def clip_audio(stem: str, folder: str = CLIPS_DIR) -> Optional[bytes]:
    if not clip_stem(stem):
        return None
    try:
        with open(os.path.join(folder, stem + ".wav"), "rb") as f:
            return f.read()
    except OSError:
        return None


def drop_clip(stem: str, folder: str = CLIPS_DIR) -> int:
    """One kept clip deleted; 1 when it was there."""
    if not clip_stem(stem):
        return 0
    gone = 0
    for ext in (".wav", ".json"):
        try:
            os.remove(os.path.join(folder, stem + ext))
            gone += ext == ".wav"
        except OSError:
            pass
    return gone


def drop_clips(folder: str = CLIPS_DIR) -> int:
    """Every kept clip deleted; how many there were."""
    gone = 0
    try:
        names = os.listdir(folder)
    except OSError:
        return 0
    for n in names:
        try:
            os.remove(os.path.join(folder, n))
            gone += n.endswith(".wav")
        except OSError:
            pass
    return gone


# ── HTTP for the dashboard ───────────────────────────────────────────────────────────────────

def make_http(token: str, heard: Heard, recording: Callable[[str], dict], cohort: Callable[..., list],
              household: Optional[Callable[[Any], int]] = None, tests: Optional[Callable[[Any], None]] = None,
              tv: Optional[Callable[[Any], bool]] = None):
    import tempfile

    class Handler(BaseHTTPRequestHandler):
        server_version = "logos-stt"

        def log_message(self, *args) -> None:
            pass

        def _send(self, status: int, body: Any) -> None:
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _allowed(self) -> bool:
            if authorised(token, self.headers.get("Authorization", "")):
                return True
            self._send(401, {"error": "unknown token"})
            return False

        def do_GET(self) -> None:
            url = urlparse(self.path)
            if url.path == "/health":
                return self._send(200, {"ok": True})
            if not self._allowed():
                return
            if url.path == "/heard":
                key = (parse_qs(url.query).get("key") or [""])[0]
                return self._send(200, {"heard": heard.find(key)})
            if url.path == "/clip":
                try:
                    row_id = int((parse_qs(url.query).get("id") or ["0"])[0])
                except ValueError:
                    row_id = 0
                audio = heard.take_audio(row_id)
                if audio is None:
                    return self._send(404, {"error": "not held"})
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Length", str(len(audio)))
                self.end_headers()
                self.wfile.write(audio)
                return
            if url.path == "/clips":                      # speaker test "unclear_capture" (7 Dec): how many kept
                return self._send(200, {"count": clip_count()})
            if url.path == "/clips/list":                 # 13 Dec: to listen to on Settings › Speaker › Tests
                return self._send(200, {"clips": clip_list()})
            if url.path == "/recordings/list":            # speaker test "record_commands" (31 Dec)
                return self._send(200, {"clips": clip_list(REC_DIR)})
            if url.path in ("/clips/audio", "/recordings/audio"):
                audio = clip_audio((parse_qs(url.query).get("id") or [""])[0],
                                   CLIPS_DIR if url.path == "/clips/audio" else REC_DIR)
                if audio is None:
                    return self._send(404, {"error": "not kept"})
                self.send_response(200)
                self.send_header("Content-Type", "audio/wav")
                self.send_header("Content-Length", str(len(audio)))
                self.end_headers()
                self.wfile.write(audio)
                return
            if url.path == "/cohort":
                channel = (parse_qs(url.query).get("channel") or [""])[0]
                if channel and channel != "speaker":
                    return self._send(400, {"error": "unknown channel"})
                return self._send(200, {"cohort": cohort(channel) if channel else cohort()})
            self._send(404, {"error": "not found"})

        def do_POST(self) -> None:
            route = urlparse(self.path).path
            if route == "/clips/delete":                  # speaker test "unclear_capture": its clips, deleted now
                if not self._allowed():
                    return
                one = (parse_qs(urlparse(self.path).query).get("id") or [""])[0]     # 13 Dec: just this one
                return self._send(200, {"deleted": drop_clip(one) if one else drop_clips()})
            if route == "/recordings/delete":             # 31 Dec: fetched by the dashboard, or deleted on the page
                if not self._allowed():
                    return
                one = (parse_qs(urlparse(self.path).query).get("id") or [""])[0]
                return self._send(200, {"deleted": drop_clip(one, REC_DIR) if one else drop_clips(REC_DIR)})
            if route not in ("/embed", "/words", "/learn", "/tv") or (route == "/words" and household is None) \
                    or (route == "/tv" and tv is None):
                return self._send(404, {"error": "not found"})
            if not self._allowed():
                return
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = 0
            if route == "/tv":                            # 16 Dec: whether the speaker's TV is on (read only, by the dashboard)
                if not 0 < length <= 256:
                    return self._send(400, {"error": "bad body"})
                try:
                    body = json.loads(self.rfile.read(length) or b"{}")
                except ValueError:
                    return self._send(400, {"error": "not JSON"})
                return self._send(200, {"on": tv(isinstance(body, dict) and body.get("on") is True)})
            if route == "/learn":
                if not 0 < length <= 1024:
                    return self._send(400, {"error": "bad body"})
                try:
                    body = json.loads(self.rfile.read(length) or b"{}")
                except ValueError:
                    return self._send(400, {"error": "not JSON"})
                return self._send(200, {"keep": heard.set_keep(bool(isinstance(body, dict) and body.get("keep") is True))})
            if route == "/words":
                if not 0 < length <= MAX_WORDS_BODY:
                    return self._send(413 if length else 400, {"error": "list missing or too large"})
                try:
                    body = json.loads(self.rfile.read(length) or b"{}")
                except ValueError:
                    return self._send(400, {"error": "not JSON"})
                body = body if isinstance(body, dict) else {}
                if tests is not None and "tests" in body:
                    tests(body.get("tests"))                  # the speaker tests' switches (7 Dec)
                return self._send(200, {"words": household(body.get("words"), body.get("names"))})
            if not 0 < length <= MAX_UPLOAD:
                return self._send(413 if length else 400, {"error": "recording missing or too large"})
            with tempfile.NamedTemporaryFile(suffix=".audio") as f:
                f.write(self.rfile.read(length))
                f.flush()
                started = time.monotonic()
                note = "note=1" in (urlparse(self.path).query or "")
                try:
                    out = recording(f.name, note=True) if note else recording(f.name)
                except Exception as e:
                    print(f"could not read a recording ({type(e).__name__})", flush=True)
                    return self._send(422, {"error": "could not read that recording"})
            print(f"{'voice note' if note else 'voice print recording'}: {out['quality'].get('speech')} s of speech, "
                  f"{len(out['pieces'])} pieces in {time.monotonic() - started:.1f} s", flush=True)
            self._send(200, out)

    return Handler


def _number(raw: Any) -> float:
    try:
        return float(str(raw).strip() or 0)
    except ValueError:
        return 0.0


def main() -> int:
    import asyncio
    from wyoming.server import AsyncServer

    token = open(os.environ.get("STT_TOKEN_FILE", "/run/stt.token")).read().strip() \
        if os.path.exists(os.environ.get("STT_TOKEN_FILE", "/run/stt.token")) else os.environ.get("STT_TOKEN", "")
    ears = Ears(os.environ.get("STT_WORDS", "/models/words"), os.environ.get("STT_SPEAKER", "/models/campplus.onnx"),
                os.environ.get("STT_COHORT", "/models/cohort"), threads=int(os.environ.get("STT_THREADS", "4")),
                # Set in the speaker file: that; not set (7 Dec): the speaker test's switch (on for trim, off for end).
                trim=None if os.environ.get("STT_TRIM", "") == "" else os.environ["STT_TRIM"] != "0",
                end=None if os.environ.get("STT_END", "") == "" else os.environ["STT_END"] == "1",
                limit_s=_number(os.environ.get("STT_LISTEN_MAX_S", "")),
                fill_key=os.environ.get("STT_FILL_KEY", ""))        # 8 Dec: the wake service's audio (gap-free start)
    heard = Heard()
    ears.words()
    ears.extractor()
    def tidy() -> None:                          # 31 Dec: held recordings go after REC_HOLD_S, dashboard or not
        while True:
            time.sleep(30)
            drop_old(REC_DIR, REC_HOLD_S)
    threading.Thread(target=tidy, daemon=True).start()
    http = ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("STT_HTTP_PORT", str(HTTP_PORT)))),
                               make_http(token, heard, ears.from_recording, ears.cohort, ears.set_household,
                                         ears.set_tests, ears.set_tv))
    threading.Thread(target=http.serve_forever, daemon=True).start()
    threading.Thread(target=lambda: (ears.cohort(), ears.cohort("speaker")), daemon=True).start()  # before the first enrolment
    port = int(os.environ.get("STT_PORT", str(WYOMING_PORT)))

    async def run() -> None:
        server = AsyncServer.from_uri(f"tcp://0.0.0.0:{port}")
        limit = f"{ears.limit_s:g} s (STT_LISTEN_MAX_S)" if ears.limit_s else "Home Assistant's"
        print(f"speech to text: listening on {port} (Wyoming) and {HTTP_PORT} (dashboard); what follows a "
              f"request is {'the speaker test switch' if ears.trim is None else 'dropped' if ears.trim else 'kept (STT_TRIM=0)'}"
              f"; a whole request {'the speaker test switch' if ears.end is None else 'ends the turn (STT_END=1)' if ears.end else 'does not end the turn'}"
              f"; listening limit: {limit}"
              f"; the start of a command from the wake: {'the speaker test switch' if ears.fill_key else 'off (no key)'}",
              flush=True)
        await server.run(make_handler(ears, heard))

    asyncio.run(run())
    return 0


if __name__ == "__main__":
    sys.exit(main())
