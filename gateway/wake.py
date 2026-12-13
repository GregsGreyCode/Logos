"""The house speaker's wake words: each agent's name (Voice VW.1, "Logos streaming").

The speaker streams what it hears to Home Assistant, and Home Assistant streams it here over the
Wyoming protocol, as a wake word service (Settings > Devices & services > Wyoming Protocol, then
the pipeline's "streaming wake word"). This server listens for the agents' names with sherpa-onnx's
open-vocabulary keyword spotter: a name is spelled into the model's word pieces, nothing is trained,
so a new or changed name works as soon as the file below changes.

- **Which names.** ``names.json``, written by the dashboard side (gateway/wake_host.py) from the
  agents' ``speaker_name:``: ``{"phrases": [{"id", "phrase", "agent", "threshold"}]}``. Read again
  whenever it changes; a connection in progress keeps the names it started with.
- **Each name is its own wake word** in the Wyoming ``info``, so Home Assistant lists them, plus
  ``logos_any`` ("Any agent's name"): choose that one in the pipeline and every name wakes it.
- **Who was called.** On a detection it notes the agent in ``heard.json`` (beside names.json), which
  ``POST /api/v2/voice/converse`` reads to pick the agent.
- **A "maybe" wakes at once (7 Dec).** When only the second check's willing spotter heard a name, ``Detection`` is
  sent straight away and the second check runs alongside, on the same audio: while it ran (0.08-0.20 s) Home
  Assistant kept streaming here, so the start of a command said in one breath after the name never reached its
  speech-to-text. The heard.json row says ``"how": "unconfirmed"`` with a ``"wake"`` id; the check's verdict goes in
  ``confirm.json`` beside it (``{"wake", "id", "confirmed": true | false | null, "answered", "took", "at"}``; null:
  speech-to-text did not answer). ``voice/converse`` waits briefly for it, and answers nothing when it says
  "not the name" (a false wake shows as a brief light on the speaker).
- **The start of the command (8 Dec, speaker test ``gap_free_start``).** Home Assistant sends this service everything
  until it reads the Detection, and speech-to-text only what follows; the spotter fires 0.3-0.7 s after the name
  ends, so a command said in one breath after it lost its first words ("Alexa, turn on the balcony" -> "Balcony.").
  Each stream's last :data:`RING_S` are kept in memory (:class:`Ring`); at a wake, the last :data:`FILL_BEFORE_S`
  and what still arrives until the stream stops go to Logos speech-to-text (``logos-wake-fill``, with the key
  ``WAKE_FILL_KEY``), which hears them with the request and drops the words up to the name (gateway/stt.py
  ``Fills``). Never on disk.
- **Nothing is kept.** Audio goes through the model and is dropped; the log has the phrase, its
  threshold and when, never sound or words. Test mode's words stay in this process's memory only
  (:class:`TestLog`), never on disk.
- **Near-misses, as numbers (2 Dec).** ``events.json`` (beside heard.json, owner-only) notes each
  detection (by the first spotter or by the second check), each "maybe" the second check turned
  down, and a *retry*: a name heard within ``RETRY_S`` of a "maybe" for the same phrase (the person
  had to say it again). Phrase id, when, and levels (loudest, room, gain) only. The dashboard tunes
  each phrase's threshold from them within hard bounds (gateway/wake_tune.py) and writes it into
  names.json, which this reads again.

Runs in the ``logos-wake`` container (infra/wake/Dockerfile). Stdlib only apart from ``wyoming`` and
``sherpa_onnx``, imported where they are used, so the parts that decide can be tested without them.
"""
from __future__ import annotations

import array
import json
import os
import re
import sys
import time
import unicodedata
from typing import Iterable, List, Mapping, Optional, Sequence

PORT = 10400                 # Wyoming's usual port for wake words
ANY = "logos_any"            # the pseudo wake word that listens for every name
ANY_PHRASE = "Any agent's name"
NAMES_FILE = "names.json"
HEARD_FILE = "heard.json"
EVENTS_FILE = "events.json"      # near-misses and detections, levels only (gateway/wake_tune.py reads it)
KEEP_EVENTS = 500
EVENTS_S = 30 * 86400
RETRY_S = 10.0                   # a name heard this soon after a "maybe" for it: the first try was missed
CONFIRM_FILE = "confirm.json"    # the second check's verdict on a wake sent before it (7 Dec), see note_verdict
TESTS_FILE = "tests.json"        # 7 Dec: the speaker tests that apply here ({"on": {id: bool}}), gateway/speaker_tests.py
TESTS_S = 3.0                    # read again at most this often
TEST_FILE = "test.json"          # {"until": epoch s, "gain": bool?}: test mode, see Utterances
TEST_LOG = "test.jsonl"          # where test mode wrote the words before 4 Dec: deleted at start, never written
TEST_KEEP = 200                  # test mode: the last stretches kept in memory
TEST_READ_PORT = 10401           # test mode's rows, on 127.0.0.1 inside the container only (wake.py --test-log)
QUIET_FILE = "quiet.json"        # gateway/wake_host.py set_quiet: agents to ignore for now
KEEP_HEARD = 10
HEARD_S = 60                 # older detections are dropped from heard.json
QUIET_S = 1.5                # one call of a name is one detection
THRESHOLD = 0.25             # sherpa-onnx's default: lower wakes more readily
BOOST = 1.0                  # keywords_score: higher favours the name over other paths
MIN_THRESHOLD, MAX_THRESHOLD = 0.05, 0.95
# The second check (28 Nov: a name said across the room was missed). A second, far more willing spotter
# runs beside the first; what only it hears is sent to Logos speech-to-text (WAKE_CHECK=host:port), and the
# speaker wakes only if the words have the name in them. The audio is sent marked as a check, so nothing of it
# is kept there and it never reaches the voice prints.
LENIENT_THRESHOLD, LENIENT_BOOST = 0.05, 2.5
# A bare name with the second check (second_check, below): its willing spotter is more willing still, since
# speech-to-text then has to have written the name itself (6 Dec: at 0.05 it stayed silent on 2 to 4 of one
# person's 10 "Alexa", each of which speech-to-text wrote correctly).
BARE_LENIENT_THRESHOLD, BARE_LENIENT_BOOST = 0.02, 4.0
CHECK_S = 2.0                # the audio sent: the name ends about now
CHECK_TIMEOUT_S = 2.5
CHECK_NAME = "logos-wake-check"   # Wyoming transcribe name: gateway/stt.py answers words only
NAME_LIKE = 0.75             # how alike a heard word must be to the name (difflib ratio)
FILLERS = {"HEY", "HI", "OK", "OKAY", "HELLO", "YO", "ALRIGHT"}
# Gap-free start (8 Dec, speaker test gap_free_start): the audio around a wake, to Logos speech-to-text.
FILL_EVENT = "logos-wake-fill"   # gateway/stt.py FILL_EVENT
RING_S = 10.0                    # each stream's last seconds, in memory only
FILL_BEFORE_S = 3.0              # sent from before the Detection: the name and what followed it
FILL_AFTER_S = 1.0               # and at most this much that still arrives after it
FILL_WAIT_S = 0.5                # sent when the stream stops (Home Assistant hangs up on reading the Detection), or then


def spell(phrase: str) -> str:
    """The words the model knows: capitals, no accents ("Zoë" -> "ZOE"), letters, apostrophes and spaces."""
    t = unicodedata.normalize("NFKD", str(phrase or ""))
    t = "".join(c for c in t if not unicodedata.combining(c)).upper()
    t = re.sub(r"[^A-Z' ]+", " ", t)
    return " ".join(t.split())


def phrase_id(phrase: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", spell(phrase).lower()).strip("_")


def clean_phrases(rows: Iterable) -> List[dict]:
    """The usable rows of names.json: a phrase with letters, a known agent, a sane threshold, no repeats."""
    out, seen = [], set()
    for row in rows or []:
        if not isinstance(row, Mapping):
            continue
        phrase, agent = str(row.get("phrase") or "").strip(), str(row.get("agent") or "").strip()
        pid = phrase_id(phrase)
        if not pid or not agent or pid in seen or pid == ANY:
            continue
        try:
            threshold = float(row.get("threshold", THRESHOLD))
        except (TypeError, ValueError):
            threshold = THRESHOLD
        try:
            boost = float(row.get("boost", BOOST))
        except (TypeError, ValueError):
            boost = BOOST
        seen.add(pid)
        out.append({"id": pid, "phrase": phrase, "agent": agent,
                    "threshold": min(max(threshold, MIN_THRESHOLD), MAX_THRESHOLD),
                    "boost": min(max(boost, 0.1), 10.0)})
        if row.get("check") is True:
            out[-1]["check"] = True       # a bare name that may have the second check (second_check, below)
    return out


def keyword_lines(phrases: Sequence[Mapping], encode) -> List[str]:
    """sherpa-onnx keyword lines, ``▁HE Y ▁F IN N :1.0 #0.25 @hey_juno``. ``encode`` turns a spelled
    phrase into word pieces (sentencepiece, in the container). A phrase it cannot spell is left out."""
    lines = []
    for p in phrases:
        pieces = [x for x in encode(spell(p["phrase"])) if x.strip()]
        if pieces:
            lines.append(f"{' '.join(pieces)} :{p['boost']:g} #{p['threshold']:g} @{p['id']}")
    return lines


def wanted(names: Optional[Sequence[str]], phrases: Sequence[Mapping]) -> List[Mapping]:
    """The phrases to listen for, given Wyoming's ``detect.names`` (None, empty or logos_any: all)."""
    if not names or ANY in names:
        return list(phrases)
    asked = set(names)
    return [p for p in phrases if p["id"] in asked]


def name_words(phrase: str) -> List[str]:
    """The words of a wake phrase that are the name ("Hey Juno" -> ["juno"])."""
    words = spell(phrase).split()
    return [w.lower() for w in words if w not in FILLERS] or [w.lower() for w in words]


def sound(word: str) -> str:
    """A word as it sounds, roughly, so speech-to-text's spelling does not matter: "ph" as "f", doubled
    letters as one, a final "ng" as "n". ("th" as "f" let "thing" in ordinary talk wake a name like "Fin", 28 Nov.)"""
    w = re.sub(r"ph", "f", word.lower())
    w = re.sub(r"(.)\1+", r"\1", w)
    return w[:-1] if w.endswith("ng") else w


CALLS = {"hey", "hi", "hay", "ey", "eh", "ok", "okay", "oi", "hello"}   # what is heard before a name in "Hey Juno"


def says_name(text: str, phrase: str) -> bool:
    """Whether the words speech-to-text heard have the wake phrase's name in them, allowing for spelling
    ("Jun", "Juno's"). Each word of the name must match a heard word (or two heard words run together)."""
    import difflib
    heard = [w.strip("'").lower() for w in spell(text).split() if w.strip("'")]
    heard = [w[:-2] if w.endswith("'s") else w for w in heard]
    pairs = [sound(h) for h in heard + [a + b for a, b in zip(heard, heard[1:])]]
    def like(n: str, h: str) -> bool:     # alike, and starting the same way ("no" is not "Juno"), or holding it ("Ajuno")
        return (h[:1] == n[:1] or n in h) and difflib.SequenceMatcher(None, n, h).ratio() >= NAME_LIKE
    names = name_words(phrase)
    if len(spell(phrase).split()) > len(names):
        # "Hey Juno": the name must come straight after a call ("hey", "hi"…), or be run into it ("Ajuno"), so
        # "a fine day" or "the thing is" in a conversation is not a name (28 Nov: it woke during a chat).
        first = sound(names[0])
        for i, w in enumerate(heard):
            run_in = len(w) > len(first) and w[0] in "ah" and like(first, sound(w))
            after_call = i > 0 and heard[i - 1] in CALLS and like(first, sound(w))
            if run_in or after_call:
                rest = [sound(x) for x in heard[i + 1:i + len(names)]]
                if all(any(like(sound(n), h) for h in rest) for n in names[1:]):
                    return True
        return False
    return bool(heard) and all(any(like(sound(n), h) for h in pairs) for n in names)


def bare(phrase: str) -> bool:
    """A name on its own ("Juno"), no call before it ("Hey Juno")."""
    words = spell(phrase).split()
    return bool(words) and len(words) == len(name_words(phrase))


def second_check(p: Mapping) -> bool:
    """Whether a phrase the first spotter was not sure of may still wake through the second check. A phrase with a
    call ("Hey Juno"): always. A bare name: only when names.json marks it (``"check": true``, set by
    gateway/wake_host.py for a name that is long and no ordinary word, like "Alexa"); "Juno" or "Home" said in a
    conversation must not wake anything (28 Nov), so those wake only when the first spotter is sure."""
    return not bare(p["phrase"]) or p.get("check") is True


def willing_phrase(p: Mapping) -> dict:
    """The phrase as the second check's willing spotter listens for it."""
    t, b = (BARE_LENIENT_THRESHOLD, BARE_LENIENT_BOOST) if bare(p["phrase"]) and second_check(p) else \
        (LENIENT_THRESHOLD, LENIENT_BOOST)
    return dict(p, threshold=min(p["threshold"], t), boost=max(p.get("boost", BOOST), b))


def says_bare(text: str, phrase: str) -> bool:
    """The second check for a bare name: speech-to-text must have heard the name itself, not a word like it. Each
    word of the name must sound the same as a heard word, or as two heard words run together ("a lexa")."""
    heard = [w.strip("'").lower() for w in spell(text).split() if w.strip("'")]
    heard = [w[:-2] if w.endswith("'s") else w for w in heard]
    pairs = {sound(h) for h in heard + [a + b for a, b in zip(heard, heard[1:])]}
    names = name_words(phrase)
    return bool(heard) and all(sound(n) in pairs for n in names)


def _edits(a: str, b: str) -> int:
    """How many letters to add, drop or change to make ``a`` into ``b``."""
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


NEAR_MIN = 5                     # a name this long at least may be taken from a near miss (near_bare)


def near_bare(text: str, phrase: str) -> bool:
    """A bare name speech-to-text wrote nearly right (7 Dec, speaker test ``name_near_miss``). 19:59 that day a real
    "Alexa" woke the speaker on a "maybe" and its second check turned it down: the willing spotter fires before the
    name is over, so the 2 s sent can end inside it, and speech-to-text writes "Alex". Taken as the name: the name with
    its end cut off, as the last word heard ("Alex", "Alexa" said last); or one sound off anywhere ("Elexa", "Lexa",
    "Alexia"; "a lexer" run together, a final "er" heard as "a"). Not two sounds off ("Alexis"), and not a cut-off
    name in the middle of what was said ("Alex said…"). Names of :data:`NEAR_MIN` letters or more only."""
    heard = [w.strip("'").lower() for w in spell(text).split() if w.strip("'")]
    heard = [w[:-2] if w.endswith("'s") else w for w in heard]
    if not heard:
        return False
    last = sound(heard[-1])
    cands = [sound(h) for h in heard + [a + b for a, b in zip(heard, heard[1:])]]
    for name in name_words(phrase):
        n = sound(name)
        if len(n) < NEAR_MIN:
            return False
        ok = False
        for h in cands:
            h = h[:-2] + "a" if h.endswith("er") and n.endswith("a") else h
            if h == n:
                ok = True
            elif _edits(h, n) == 1:
                clipped = n.startswith(h)                  # its end cut off: only as the last word heard
                ok = not clipped or h == last
            elif h == last and n.startswith(h) and len(n) - len(h) <= 2 and len(h) >= 4:
                ok = True                                  # "Alex" for "Alexa", said last
            if ok:
                break
        if not ok:
            return False
    return True


def heard_name(text: str, phrase: str, near: bool = False) -> bool:
    """What the second check asks of the words speech-to-text heard, for this phrase. ``near``: a bare name may also
    be a near miss (:func:`near_bare`)."""
    if bare(phrase):
        return says_bare(text, phrase) or (near and near_bare(text, phrase))
    return says_name(text, phrase)


def float_to_pcm(samples) -> bytes:
    out = array.array("h", (int(max(-1.0, min(1.0, x)) * 32767) for x in samples))
    if sys.byteorder == "big":
        out.byteswap()
    return out.tobytes()


async def check(address: tuple, pcm: bytes, rate: int, timeout: float = CHECK_TIMEOUT_S) -> Optional[str]:
    """The words Logos speech-to-text hears in ``pcm`` (16-bit mono), or None when it does not answer."""
    import asyncio
    from wyoming.asr import Transcribe, Transcript
    from wyoming.audio import AudioChunk, AudioStart, AudioStop
    from wyoming.client import AsyncTcpClient

    async def ask() -> Optional[str]:
        async with AsyncTcpClient(*address) as client:
            await client.write_event(Transcribe(name=CHECK_NAME).event())
            await client.write_event(AudioStart(rate=rate, width=2, channels=1).event())
            step = rate * 2 // 10
            for i in range(0, len(pcm), step):
                await client.write_event(AudioChunk(rate=rate, width=2, channels=1, audio=pcm[i:i + step]).event())
            await client.write_event(AudioStop().event())
            while True:
                event = await client.read_event()
                if event is None:
                    return None
                if Transcript.is_type(event.type):
                    return Transcript.from_event(event).text or ""
    try:
        return await asyncio.wait_for(ask(), timeout)
    except (OSError, asyncio.TimeoutError, ValueError):
        return None


class Ring:
    """A stream's last ``seconds`` of 16-bit audio, in memory only (8 Dec, gap-free start). Never written anywhere:
    :meth:`last` is handed to speech-to-text at a wake (:func:`push_fill`) and the ring goes with the stream."""

    def __init__(self, seconds: float = RING_S, rate: int = 16000) -> None:
        import collections
        self.size = int(seconds * rate) * 2
        self._chunks: "collections.deque[bytes]" = collections.deque()
        self._n = 0

    def add(self, pcm: bytes) -> None:
        if not pcm:
            return
        self._chunks.append(bytes(pcm))
        self._n += len(pcm)
        while self._chunks and self._n - len(self._chunks[0]) >= self.size:
            self._n -= len(self._chunks.popleft())

    def last(self, seconds: float, rate: int = 16000) -> bytes:
        """The last ``seconds`` (whole samples), or all there is."""
        want = min(self._n, int(seconds * rate) * 2)
        return b"".join(self._chunks)[self._n - want:] if want else b""

    def clear(self) -> None:
        self._chunks.clear()
        self._n = 0

    def __len__(self) -> int:
        return self._n


def fill_key(env: Optional[Mapping[str, str]] = None) -> str:
    """The key speech-to-text takes the audio around a wake with (``WAKE_FILL_KEY``, gateway/wake_host.py); "" when
    there is none (older hosts): nothing is sent."""
    return (os.environ if env is None else env).get("WAKE_FILL_KEY", "").strip()


async def push_fill(address: tuple, key: str, row: Mapping, pcm: bytes, timeout: float = 2.0) -> bool:
    """The audio around a wake to Logos speech-to-text (gateway/stt.py ``logos-wake-fill``): ``row`` is ``{"at",
    "phrase", "rate", "detected"}`` (detected: the samples before the Detection), ``pcm`` 16-bit mono. Fire and
    forget: True when it was written."""
    import asyncio
    from wyoming.client import AsyncTcpClient
    from wyoming.event import Event

    async def send() -> None:
        async with AsyncTcpClient(*address) as client:
            await client.write_event(Event(FILL_EVENT, {"key": key, **row}, payload=pcm))
    try:
        await asyncio.wait_for(send(), timeout)
        return True
    except (OSError, asyncio.TimeoutError, ValueError):
        return False


def check_address(env: Optional[Mapping[str, str]] = None) -> Optional[tuple]:
    raw = (os.environ if env is None else env).get("WAKE_CHECK", "").strip()
    host, _, port = raw.rpartition(":")
    try:
        return (host, int(port)) if host and 1 <= int(port) <= 65535 else None
    except ValueError:
        return None


def quiet(path: str, agent: str, now: Optional[float] = None) -> bool:
    """Whether ``agent``'s wake words are to be ignored now (quiet.json, written by the dashboard while its
    person records a voice message to it in Logos)."""
    now = time.time() if now is None else now
    try:
        return float((read_json(path).get("agents") or {}).get(agent) or 0) > now
    except (TypeError, ValueError, AttributeError):
        return False


def reported_name(names: Optional[Sequence[str]], pid: str) -> str:
    """The name to report: Home Assistant drops a detection whose name is not the one it asked for,
    so when it asked for logos_any that is the answer (who was called goes in heard.json)."""
    return ANY if names and ANY in names and pid not in names else pid


def read_json(path: str) -> dict:
    try:
        with open(path) as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


_tests: dict = {"at": -1e9, "state": None, "on": {}}


def switch_on(state: str, sid: str, default: bool = True, now: Optional[float] = None) -> bool:
    """A speaker test's switch (Settings › Speaker › Tests), from ``tests.json`` in the state folder, written by the
    dashboard (gateway/speaker_tests.py write_wake_copy); read again every :data:`TESTS_S`. Not there: ``default``
    (the behaviour before the switches)."""
    now = time.monotonic() if now is None else now
    if now - _tests["at"] >= TESTS_S or _tests["state"] != state:
        got = read_json(os.path.join(state, TESTS_FILE)).get("on")
        _tests.update(at=now, state=state, on=got if isinstance(got, Mapping) else {})
    v = _tests["on"].get(sid)
    return v if isinstance(v, bool) else default


def note_heard(path: str, row: Mapping, now: Optional[float] = None) -> None:
    """Add a detection to heard.json (newest last), dropping the stale ones. Atomic replace."""
    now = time.time() if now is None else now
    rows = [r for r in (read_json(path).get("heard") or [])
            if isinstance(r, Mapping) and now - float(r.get("at") or 0) < HEARD_S]
    rows = (rows + [dict(row, at=now)])[-KEEP_HEARD:]
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump({"heard": rows}, f)
    os.chmod(tmp, 0o644)
    os.replace(tmp, path)


def note_verdict(path: str, row: Mapping, now: Optional[float] = None) -> None:
    """Add the second check's verdict on an unconfirmed wake to confirm.json (newest last, the last ``KEEP_HEARD``,
    none older than ``HEARD_S``). Never the words. Readable by the dashboard, as heard.json is. Atomic replace."""
    now = time.time() if now is None else now
    rows = [r for r in (read_json(path).get("verdicts") or [])
            if isinstance(r, Mapping) and now - float(r.get("at") or 0) < HEARD_S]
    rows = (rows + [dict(row, at=now)])[-KEEP_HEARD:]
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump({"verdicts": rows}, f)
    os.chmod(tmp, 0o644)
    os.replace(tmp, path)


_wake_ids = iter(range(1, 1 << 62))


def wake_id(pid: str, now: Optional[float] = None) -> str:
    """An id for one unconfirmed wake, shared by its heard.json row and its verdict."""
    return f"{(time.time() if now is None else now):.3f}-{next(_wake_ids)}-{pid}"[:80]


def note_event(path: str, row: Mapping, now: Optional[float] = None) -> None:
    """Add an event to events.json (levels and phrase ids only, never sound or words); owner-only, capped."""
    now = time.time() if now is None else now
    rows = [r for r in (read_json(path).get("events") or [])
            if isinstance(r, Mapping) and now - float(r.get("at") or 0) < EVENTS_S]
    rows = (rows + [dict(row, at=round(now, 2))])[-KEEP_EVENTS:]
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"events": rows}, f)
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def test_mode(path: str, now: Optional[float] = None) -> dict:
    """The test file's contents while its ``until`` is still ahead, else {}."""
    data = read_json(path)
    try:
        until = float(data.get("until", 0))
    except (TypeError, ValueError):
        until = 0.0
    return data if (time.time() if now is None else now) < until else {}


class TestLog:
    """Test mode's rows, in memory only (4 Dec: the words heard are never written to disk). At most ``keep``;
    emptied when test mode goes off or its time runs out. Read with ``docker exec logos-wake python /app/wake.py
    --test-log`` (a listener on 127.0.0.1 inside the container, not published)."""
    __test__ = False                 # not a pytest test class

    def __init__(self, keep: int = TEST_KEEP) -> None:
        import collections
        self._rows = collections.deque(maxlen=keep)

    def add(self, row: dict) -> None:
        self._rows.append(row)

    def rows(self) -> List[dict]:
        return list(self._rows)

    def clear(self) -> None:
        self._rows.clear()

    def __len__(self) -> int:
        return len(self._rows)


def tidy_test(state: str, log: TestLog, now: Optional[float] = None) -> bool:
    """Test mode off (or run out): forget its rows. Returns whether it is on."""
    on = bool(test_mode(os.path.join(state, TEST_FILE), now))
    if not on:
        log.clear()
    return on


def drop_old_test_log(state: str) -> bool:
    """Delete the words file older versions wrote (``test.jsonl``); True if there was one."""
    try:
        os.remove(os.path.join(state, TEST_LOG))
        return True
    except FileNotFoundError:
        return False
    except OSError as e:
        print(f"wake words: could not delete an old {TEST_LOG}: {e}", flush=True)
        return False


class Utterances:
    """Test mode (4 Dec: "we need to know what it thinks it's hearing"): cuts the stream into stretches of sound.

    While ``test.json`` beside names.json has an ``until`` still ahead, a name wakes nothing (no Detection is sent, so
    no request is made) and each stretch of sound is noted in memory (:class:`TestLog`): how long, how loud against
    the room, the words speech-to-text heard in it, and which spotter heard which name. Never on disk; forgotten
    when the test ends or runs out, and when the container restarts. A stretch starts when a chunk is ``OVER_DB``
    above the room and ends after ``END_S`` without one."""

    OVER_DB, MIN_DB, END_S, MIN_S, MAX_S, PRE_S = 10.0, -55.0, 0.7, 0.2, 5.0, 0.3

    def __init__(self) -> None:
        self.pre: list = []
        self.cur: Optional[dict] = None

    def feed(self, samples, rate: int, t: float, level: float, room: float) -> Optional[dict]:
        """One chunk in; a finished stretch out ({"start", "s", "loud", "room", "audio"}), or None."""
        loud = level >= max(room + self.OVER_DB, self.MIN_DB)
        if self.cur is None:
            if not loud:
                self.pre.append(samples)
                while sum(len(a) for a in self.pre[1:]) >= self.PRE_S * rate:
                    self.pre.pop(0)
                return None
            self.cur = {"start": t, "last": t, "loud": level, "room": room, "audio": self.pre + [samples]}
            self.pre = []
            return None
        cur = self.cur
        cur["audio"].append(samples)
        if loud:
            cur["last"], cur["loud"] = t, max(cur["loud"], level)
        if t - cur["last"] < self.END_S and t - cur["start"] < self.MAX_S:
            return None
        self.cur = None
        spoken = cur["last"] - cur["start"] + len(samples) / rate
        if spoken < self.MIN_S:
            return None
        return {"start": cur["start"], "s": round(spoken, 2), "loud": round(cur["loud"], 1),
                "room": round(cur["room"], 1), "audio": cur["audio"]}


def fixed_db(env: Optional[Mapping[str, str]] = None) -> float:
    try:
        return max(0.0, min(float((os.environ if env is None else env).get("WAKE_FIXED_DB", "0") or 0), 36.0))
    except ValueError:
        return 0.0


def pcm_to_float(audio: bytes) -> "array.array":
    samples = array.array("h")
    samples.frombytes(audio[: len(audio) // 2 * 2])
    if sys.byteorder == "big":
        samples.byteswap()
    return array.array("f", (s / 32768.0 for s in samples))


class Gain:
    """Raises quiet speech before the spotter hears it (28 Nov: "Hey Juno" from across the room was missed).

    Off by default since 3 Dec (``WAKE_GAIN=1`` in ~/.config/logos/speaker turns it on): the Voice PE's audio chip
    applies its own automatic gain before the audio leaves the speaker, so this was a second one on top. Off, it
    changes nothing in the sound and still reports the levels.

    The keyword model was trained on speech at ordinary loudness; a name said a few metres from the speaker
    reaches it 15-25 dB quieter. Each chunk is scaled so that the loudest 100 ms of the last two seconds
    sits near ``TARGET_DB``, by at most ``MAX_DB`` and never down (and never so far that a peak clips); silence (below ``FLOOR_DB``) is left as it is,
    so a quiet room is not turned into hiss. The gain rises at most ``STEP_DB`` per chunk, so speech is not
    pumped, and falls at once when the sound gets loud. It also reports the loudest speech of each stretch of sound (levels only, never sound)."""

    TARGET_DB, MAX_DB, FLOOR_DB, STEP_DB = -24.0, 18.0, -58.0, 3.0
    PEAK = 0.9                  # a raised chunk's loudest sample stays under this (no clipping)
    WINDOW_S, ROOM_S = 2.0, 10.0

    def __init__(self, on: bool = True, fixed: float = 0.0) -> None:
        self.on, self.db, self.peaks, self.room = on, 0.0, [], []   # (time s, dBFS) of 100 ms frames
        # A steady gain before everything else (``WAKE_FIXED_DB``, 4 Dec): for a speaker that sends its unlevelled
        # microphone channel, where a voice across the room arrives far below what the model was trained on and the
        # slow raise above has no time to act within a short name. Held back per chunk so no peak clips.
        self.fixed = max(0.0, min(float(fixed), 36.0))
        self.loud = -120.0

    def numbers(self) -> dict:
        """The same levels as numbers, for events.json."""
        room = sorted(db for _, db in self.room)
        return {"loud": round(self.loud, 1), "room": round(room[len(room) // 5] if room else -120.0, 1),
                "gain": round(self.db, 1)}

    def levels(self) -> str:
        """The name's loudness against the room's, for the log (levels only)."""
        room = sorted(db for _, db in self.room)
        quiet = room[len(room) // 5] if room else -120.0
        return f"loudest {self.loud:.0f} dBFS, room {quiet:.0f} dBFS, raised {self.db:.0f} dB"

    @staticmethod
    def level(frame) -> float:
        import math
        if not frame:
            return -120.0
        rms = math.sqrt(sum(x * x for x in frame) / len(frame))
        return 20 * math.log10(rms) if rms > 1e-6 else -120.0

    def __call__(self, samples, rate: int, t: float):
        if self.fixed >= 0.05:
            peak = max((abs(x) for x in samples), default=0.0)
            g = 10 ** (self.fixed / 20)
            if peak * g > self.PEAK:
                g = self.PEAK / peak
            samples = array.array("f", (x * g for x in samples))
        n = max(1, rate // 10)
        for i in range(0, len(samples), n):
            frame = (t + i / rate, self.level(samples[i:i + n]))
            self.peaks.append(frame)
            self.room.append(frame)
        self.peaks = [p for p in self.peaks if p[0] >= t - self.WINDOW_S]
        self.room = [p for p in self.room if p[0] >= t - self.ROOM_S]
        loud = self.loud = max((db for _, db in self.peaks), default=-120.0)
        if not self.on:
            return samples
        want = 0.0 if loud < self.FLOOR_DB else min(max(self.TARGET_DB - loud, 0.0), self.MAX_DB)
        # Down at once, up slowly (2 Dec: "if I said hey home loudly it wouldn't understand, but at room level, maybe a
        # 3/10 loudness, it was fine"). A room's own murmur keeps the gain near its top between conversations; a loud name
        # then came in raised by up to 18 dB and was clipped to a square wave for its first few hundred ms, while the gain
        # came down 3 dB a chunk. Now it drops the moment the sound is loud, and never so far that a chunk's peak clips.
        self.db = want if want < self.db else self.db + min(self.STEP_DB, want - self.db)
        peak = max((abs(x) for x in samples), default=0.0)
        if peak > 1e-6:
            import math
            self.db = max(0.0, min(self.db, 20 * math.log10(self.PEAK / peak)))
        if self.db < 0.05:
            return samples
        g = 10 ** (self.db / 20)
        return array.array("f", (max(-1.0, min(1.0, x * g)) for x in samples))


class Spotter:
    """The keyword spotter, made again when names.json changes."""

    def __init__(self, model_dir: str, names_path: str, tmp_dir: str = "/tmp", threads: int = 1):
        self.model_dir, self.names_path, self.tmp_dir, self.threads = model_dir, names_path, tmp_dir, threads
        self._mtime: Optional[float] = None
        self.phrases: List[dict] = []
        self.kws = None
        self.lenient = None          # the willing spotter of the second check (None without WAKE_CHECK)
        self.check_address = check_address()
        import sentencepiece
        self._sp = sentencepiece.SentencePieceProcessor(model_file=os.path.join(model_dir, "bpe.model"))

    def encode(self, text: str) -> List[str]:
        return list(self._sp.encode(text, out_type=str))

    def refresh(self) -> None:
        try:
            mtime = os.stat(self.names_path).st_mtime
        except OSError:
            mtime = None
        if self.kws is not None and mtime == self._mtime:
            return
        self._mtime = mtime
        phrases = clean_phrases(read_json(self.names_path).get("phrases"))
        lines = keyword_lines(phrases, self.encode)
        self.phrases = [p for p in phrases if any(l.endswith("@" + p["id"]) for l in lines)]
        if not lines:
            self.kws = None
            print("wake words: no names yet (names.json is empty)", flush=True)
            return
        import sherpa_onnx
        kfile = os.path.join(self.tmp_dir, "keywords.txt")
        with open(kfile, "w") as f:
            f.write("\n".join(lines) + "\n")
        m = self.model_dir

        def spotter(path):
            return sherpa_onnx.KeywordSpotter(
                tokens=os.path.join(m, "tokens.txt"), encoder=os.path.join(m, "encoder.onnx"),
                decoder=os.path.join(m, "decoder.onnx"), joiner=os.path.join(m, "joiner.onnx"),
                keywords_file=path, num_threads=self.threads, keywords_score=BOOST,
                keywords_threshold=THRESHOLD, num_trailing_blanks=1, provider="cpu")
        self.kws = spotter(kfile)
        self.lenient = None
        if self.check_address:
            willing = [willing_phrase(p) for p in self.phrases]
            lfile = os.path.join(self.tmp_dir, "keywords-willing.txt")
            with open(lfile, "w") as f:
                f.write("\n".join(keyword_lines(willing, self.encode)) + "\n")
            self.lenient = spotter(lfile)
        print("wake words: " + ", ".join(f"{p['phrase']} -> {p['agent']} (#{p['threshold']:g}"
                                          f"{', second check' if bare(p['phrase']) and second_check(p) else ''})"
                                          for p in self.phrases)
              + (f"; second check through {self.check_address[0]}:{self.check_address[1]}" if self.lenient else ""),
              flush=True)


def info_event(phrases: Sequence[Mapping]):
    from wyoming.info import Attribution, Info, WakeModel, WakeProgram
    k2 = Attribution(name="k2-fsa", url="https://github.com/k2-fsa/sherpa-onnx")
    models = [WakeModel(name=ANY, phrase=ANY_PHRASE, description="Every agent's name (Logos picks the agent)",
                        attribution=k2, installed=True, version=None, languages=["en"])]
    models += [WakeModel(name=p["id"], phrase=p["phrase"], description=f"{p['phrase']} ({p['agent']})",
                         attribution=k2, installed=True, version=None, languages=["en"]) for p in phrases]
    return Info(wake=[WakeProgram(name="logos", description="Logos: each agent wakes to its name",
                                  attribution=Attribution(name="Logos", url="https://github.com/GregsGreyCode/Logos"),
                                  installed=True, version="1", models=models)]).event()


CLIPS_FILE = "clips.json"     # 7 Dec: {"until": epoch}: while ahead, each detection keeps the audio before it
CLIPS_DIR = "clips"
CLIPS_MAX = 20


def keep_clip(state: str, pcm: bytes, rate: int, row: Mapping, now: Optional[float] = None) -> Optional[str]:
    """While ``clips.json`` says so (a test the Household Admin turned on), keep the ``CHECK_S`` of audio before a
    detection as a .wav with what was heard in it, to see whether the start of the command is in it (the wake stage
    takes it and speech-to-text never gets it). At most ``CLIPS_MAX``; none once the time is up. Never raises."""
    import wave
    try:
        if not test_mode(os.path.join(state, CLIPS_FILE), now):
            return None
        folder = os.path.join(state, CLIPS_DIR)
        os.makedirs(folder, mode=0o700, exist_ok=True)
        stem = time.strftime("%H%M%S", time.localtime(now)) + f"-{int(((now or time.time()) % 1) * 1000):03d}"
        with wave.open(os.path.join(folder, stem + ".wav"), "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate); w.writeframes(pcm)
        with open(os.path.join(folder, stem + ".json"), "w") as f:
            json.dump(dict(row), f)
        old = sorted(n for n in os.listdir(folder) if n.endswith(".wav"))
        for n in old[:-CLIPS_MAX]:
            for ext in (".wav", ".json"):
                try:
                    os.remove(os.path.join(folder, n[:-4] + ext))
                except OSError:
                    pass
        return stem
    except (OSError, ValueError) as e:
        print(f"wake words: could not keep a clip: {e}", flush=True)
        return None


def make_handler(spotter: Spotter, heard_path: str, quiet_path: str = "", events_path: str = "",
                 test_rows: Optional[TestLog] = None):
    quiet_path = quiet_path or os.path.join(os.path.dirname(heard_path), QUIET_FILE)
    events_path = events_path or os.path.join(os.path.dirname(heard_path), EVENTS_FILE)
    test_path = os.path.join(os.path.dirname(heard_path), TEST_FILE)
    confirm_path = os.path.join(os.path.dirname(heard_path), CONFIRM_FILE)
    state = os.path.dirname(heard_path)
    test_rows = test_rows if test_rows is not None else TestLog()
    maybes: dict = {}                 # phrase id -> when the second check last turned it down (monotonic)
    checks: set = set()               # the second checks running alongside a wake already sent (kept referenced)
    key = fill_key()                  # 8 Dec: gap-free start; none: nothing is kept or sent

    # Named note, not event: inside handle_event(self, event) the Wyoming event hides a function called event, and
    # every "maybe" then ended the stream with "Event object is not callable" (3 Dec). ``levels``: Gain.numbers().
    def note(kind: str, pid: str, levels: Mapping, **extra) -> None:
        try:
            note_event(events_path, {"kind": kind, "id": pid, **levels, **extra})
        except OSError as e:
            print(f"wake words: could not write {EVENTS_FILE}: {e}", flush=True)
    from wyoming.audio import AudioChunk, AudioStart, AudioStop
    from wyoming.info import Describe
    from wyoming.ping import Ping, Pong
    from wyoming.server import AsyncEventHandler
    from wyoming.wake import Detect, Detection, NotDetected

    class Handler(AsyncEventHandler):
        def __init__(self, *args, **kwargs) -> None:
            super().__init__(*args, **kwargs)
            self.names: Optional[List[str]] = None
            self.stream = None
            self.kws = None
            self.listen: dict = {}
            self.samples = 0          # audio seen in this stream, for the detection's timestamp
            self.rate = 16000
            self.quiet_until = 0.0
            self.detected = False
            # Off unless WAKE_GAIN=1 (3 Dec): the speaker's own audio chip already levels what it sends (automatic gain),
            # and a second gain on top raised the room with the voice. The levels are still measured and logged.
            self.gain = Gain(os.environ.get("WAKE_GAIN", "0") == "1", fixed_db())
            self.lstream = None
            self.willing = None
            self.recent: list = []    # the last CHECK_S of audio (after the gain), for the second check
            self.recent_n = 0
            self.lquiet_until = 0.0
            self.test: dict = {}      # test mode (see Utterances): on while test.json says so
            self.test_checked = 0.0
            self.cuts = Utterances()
            self.hits: list = []      # (stream s, phrase id, "first" | "willing") while testing
            self.ring = Ring()        # 8 Dec: the stream's last RING_S, in memory only (gap-free start)
            self.fill: Optional[dict] = None    # the audio around the last wake, until it is sent

        def _filling(self) -> bool:
            """Gap-free start (speaker test ``gap_free_start``): on, with somewhere to send to and the key."""
            return bool(key) and spotter.check_address is not None and switch_on(state, "gap_free_start")

        def _start_fill(self, p: Mapping, rate: int) -> None:
            """A Detection was just sent: the last :data:`FILL_BEFORE_S` go to speech-to-text with what still arrives
            until the stream stops (:meth:`_send_fill`). The name is in it, whichever spotter heard it."""
            import asyncio
            self._flush_fill()
            before = self.ring.last(FILL_BEFORE_S, rate)
            fill = {"row": {"at": round(time.time(), 3), "phrase": p["phrase"], "rate": rate,
                            "detected": len(before) // 2},
                    "before": before, "after": bytearray(), "done": asyncio.Event()}
            self.fill = fill
            task = asyncio.ensure_future(self._send_fill(fill))
            checks.add(task)
            task.add_done_callback(checks.discard)

        def _flush_fill(self) -> None:
            """The stream stopped (or another wake came): the fill waiting for more audio goes now."""
            if self.fill is not None:
                self.fill["done"].set()
                self.fill = None

        async def _send_fill(self, fill: dict) -> None:
            import asyncio
            try:
                await asyncio.wait_for(fill["done"].wait(), FILL_WAIT_S)
            except asyncio.TimeoutError:
                pass
            fill["done"].set()
            if self.fill is fill:
                self.fill = None
            pcm = fill["before"] + bytes(fill["after"])
            fill["before"], fill["after"] = b"", bytearray()
            if not await push_fill(spotter.check_address, key, fill["row"], pcm):
                print("wake words: the start of the command could not be sent to speech-to-text", flush=True)

        async def disconnect(self) -> None:
            self._flush_fill()           # Home Assistant hangs up as soon as it has read the Detection
            self.ring.clear()

        def _testing(self, gain_default: bool) -> bool:
            now = time.monotonic()
            if now - self.test_checked >= 1.0:
                self.test_checked, was = now, bool(self.test)
                self.test = test_mode(test_path)
                if bool(self.test) != was:
                    print(f"wake words: test mode {'on: names wake nothing' if self.test else 'off'}", flush=True)
                if not self.test:
                    test_rows.clear()          # off or run out: what it heard is forgotten
                self.gain.on = bool(self.test.get("gain", gain_default)) if self.test else gain_default
                try:
                    self.gain.fixed = max(0.0, min(float(self.test.get("fixed", fixed_db())), 36.0)) if self.test else fixed_db()
                except (TypeError, ValueError):
                    self.gain.fixed = fixed_db()
            return bool(self.test)

        async def _report(self, cut: dict, rate: int) -> None:
            """One stretch of sound in test mode: what speech-to-text heard in it, and what the spotters did."""
            words = await check(spotter.check_address, float_to_pcm([x for a in cut["audio"] for x in a]), rate,
                                timeout=8.0) if spotter.check_address else None
            hits = [h for h in self.hits if h[0] >= cut["start"] - 0.5]
            self.hits = []
            first = sorted({h[1] for h in hits if h[2] == "first"})
            willing = sorted({h[1] for h in hits if h[2] == "willing"})
            by_words = [pid for pid in willing if words and heard_name(words, self.listen[pid]["phrase"])]
            row = {"at": time.strftime("%H:%M:%S"), "t": round(time.time(), 1), "s": cut["s"], "loud": cut["loud"], "room": cut["room"],
                   "raise": bool(self.gain.on), "fixed": self.gain.fixed, "heard": words, "first": first, "willing": willing,
                   "wake": (first or by_words or [None])[0]}
            if test_mode(test_path):          # the test may have ended while speech-to-text answered
                test_rows.add(row)            # memory only, never on disk

        def _start(self) -> None:
            spotter.refresh()
            self.kws, self.samples, self.detected = spotter.kws, 0, False
            self.listen = {p["id"]: p for p in wanted(self.names, spotter.phrases)}
            self.stream = self.kws.create_stream() if self.kws is not None and self.listen else None
            self.willing = spotter.lenient if self.stream is not None else None
            self.lstream = self.willing.create_stream() if self.willing is not None else None
            self.recent, self.recent_n = [], 0
            self._flush_fill()
            self.ring.clear()

        def _keep(self, audio, rate: int) -> None:
            self.recent.append(audio)
            self.recent_n += len(audio)
            while self.recent and self.recent_n - len(self.recent[0]) >= CHECK_S * rate:
                self.recent_n -= len(self.recent.pop(0))

        async def _detect(self, pid: str, p: Mapping, rate: int, how: str, wake: str = "") -> bool:
            """Wake the speaker for ``p``; True when a Detection was sent. ``wake``: an unconfirmed wake's id (the
            second check runs alongside, :meth:`_confirm`, and its events are noted there)."""
            if quiet(quiet_path, p["agent"]):
                print(f"ignored {p['phrase']!r}: a voice message to {p['agent']} is being recorded in Logos", flush=True)
                self.quiet_until = self.lquiet_until = time.monotonic() + QUIET_S
                return False
            now = time.monotonic()
            self.quiet_until = self.lquiet_until = now + QUIET_S
            self.detected = True
            if self.test:                     # test mode: noted, nothing woken
                self.hits.append((self.samples / rate, pid, "first"))
                return False
            at_ms = int(self.samples * 1000 / rate)
            recheck = how.startswith("second check")
            if not wake:
                note("recheck" if recheck else "detect", pid, self.gain.numbers())
                if now - maybes.pop(pid, -1e9) <= RETRY_S:
                    note("retry", pid, self.gain.numbers())     # said again after a "maybe": the first try was missed
            try:
                note_heard(heard_path, {"agent": p["agent"], "id": pid, "phrase": p["phrase"],
                                        "how": "unconfirmed" if wake else "recheck" if recheck else "spotter",
                                        **({"wake": wake} if wake else {})})
            except OSError as e:
                print(f"wake words: could not write {HEARD_FILE}: {e}", flush=True)
            print(f"heard {p['phrase']!r} -> {p['agent']} ({how}) at {at_ms / 1000:.2f} s into the stream; "
                  f"{self.gain.levels()}", flush=True)
            await self.write_event(Detection(name=reported_name(self.names, pid), timestamp=at_ms).event())
            if self._filling():               # 8 Dec: the start of the command, to speech-to-text
                self._start_fill(p, rate)
            clips = test_mode(os.path.join(os.path.dirname(heard_path), CLIPS_FILE))
            if clips and clips.get("only") != "turned_down":      # 7 Dec: after the detection is sent
                import asyncio
                upto = self.recent + ([getattr(self, "last_audio", [])] if how.startswith("threshold") else [])
                asyncio.ensure_future(self._clip(float_to_pcm([x for a in upto for x in a]), how, at_ms, rate))
            return True

        async def _confirm(self, pid: str, p: Mapping, pcm: bytes, rate: int, wake: str, levels: Mapping) -> Optional[bool]:
            """The second check of a wake already sent (7 Dec): its verdict into confirm.json, and the events and
            "maybe" bookkeeping as when the check came first. True: the name; False: not the name; None: no answer
            from speech-to-text (Logos then answers, as for a verdict that came too late). Never raises."""
            started = time.monotonic()
            try:
                words = await check(spotter.check_address, pcm, rate)
            except Exception as e:            # check() catches its own; anything else is no answer
                print(f"wake words: second check failed: {type(e).__name__}", flush=True)
                words = None
            took = time.monotonic() - started
            ok = None if words is None else heard_name(words, p["phrase"], switch_on(state, "name_near_miss"))
            if not ok:
                self._turned_down(pcm, rate, p, words, took, ok)
            try:
                note_verdict(confirm_path, {"wake": wake, "id": pid, "confirmed": ok, "answered": words is not None,
                                            "took": round(took, 2)})
            except OSError as e:
                print(f"wake words: could not write {CONFIRM_FILE}: {e}", flush=True)
            if ok:
                note("recheck", pid, levels)
                if time.monotonic() - maybes.pop(pid, -1e9) <= RETRY_S:
                    note("retry", pid, levels)    # said again after a "maybe": the first try was missed
                print(f"confirmed {p['phrase']!r} -> {p['agent']} (second check alongside, {took:.2f} s)", flush=True)
            else:
                maybes[pid] = time.monotonic()
                note("maybe", pid, levels, answered=words is not None)
                print(f"maybe {p['phrase']!r}: {'no answer from speech-to-text' if words is None else 'not the name'} "
                      f"({took:.2f} s, after the wake was sent){'' if words is None else ': nothing will answer'}",
                      flush=True)
            return ok

        def _turned_down(self, pcm: bytes, rate: int, p: Mapping, words: Optional[str], took: float,
                         verdict: Optional[bool]) -> None:
            """A second check that turned a name down (or got no answer), kept while the clip test is on (7 Dec,
            speaker test ``unclear_capture``): its audio and what speech-to-text heard in it, to see why. The words
            go only into the clip's own file, and only while the test is on (keep_clip). Never raises."""
            try:
                if test_mode(os.path.join(state, CLIPS_FILE)):
                    stem = keep_clip(state, pcm, rate, {"how": "second check turned it down", "phrase": p["phrase"],
                                                         "verdict": verdict, "took": round(took, 2), "heard": words,
                                                         "seconds": round(len(pcm) / 2 / rate, 2)})
                    print(f"wake words: clip {stem} kept (second check turned the name down)", flush=True)
            except Exception as e:
                print(f"wake words: could not keep a clip: {type(e).__name__}", flush=True)

        async def _clip(self, pcm: bytes, how: str, at_ms: int, rate: int) -> None:
            words = await check(spotter.check_address, pcm, rate, timeout=8.0) if spotter.check_address else None
            stem = keep_clip(os.path.dirname(heard_path), pcm, rate,
                             {"how": how, "at_ms": at_ms, "seconds": round(len(pcm) / 2 / rate, 2), "heard": words})
            print(f"wake words: clip {stem} kept; heard in it: {words!r}", flush=True)

        async def handle_event(self, event) -> bool:
            if Describe.is_type(event.type):
                spotter.refresh()
                await self.write_event(info_event(spotter.phrases))
                return True
            if Ping.is_type(event.type):
                await self.write_event(Pong().event())
                return True
            if Detect.is_type(event.type):
                self.names = Detect.from_event(event).names or None
                self.stream = None
                return True
            if AudioStart.is_type(event.type):
                self.rate = AudioStart.from_event(event).rate or 16000
                self._start()
                return True
            if AudioChunk.is_type(event.type):
                if self.stream is None and self.kws is None:
                    self._start()
                if self.stream is None:
                    return True
                chunk = AudioChunk.from_event(event)
                if chunk.width != 2 or chunk.channels != 1:
                    return True              # Home Assistant always sends 16-bit mono
                rate = chunk.rate or self.rate
                t = self.samples / rate
                self.samples += len(chunk.audio) // 2
                # 8 Dec, gap-free start: what arrives after a wake joins its fill; every chunk goes in the ring first,
                # so the one that wakes it is in what is sent. Memory only.
                fill = self.fill
                if fill is not None and not fill["done"].is_set() and len(fill["after"]) < FILL_AFTER_S * rate * 2:
                    fill["after"] += chunk.audio
                if self._filling():
                    self.ring.add(chunk.audio)
                elif len(self.ring):
                    self.ring.clear()
                raw = pcm_to_float(chunk.audio)
                testing = self._testing(os.environ.get("WAKE_GAIN", "0") == "1")
                audio = self.gain(raw, rate, t)
                if testing:
                    heard = audio if self.gain.fixed >= 0.05 and not self.gain.on else raw
                    cut = self.cuts.feed(heard, rate, t, Gain.level(heard), self.gain.numbers()["room"])
                    if cut is not None:
                        import asyncio
                        asyncio.ensure_future(self._report(cut, rate))
                self.last_audio = audio      # 7 Dec: a threshold detection comes before this chunk is kept (clips)
                self.stream.accept_waveform(rate, audio)
                sure = False
                while self.kws.is_ready(self.stream):
                    self.kws.decode_stream(self.stream)
                    pid = self.kws.get_result(self.stream)
                    if not pid:
                        continue
                    self.kws.reset_stream(self.stream)
                    p = self.listen.get(pid)
                    if p is None or time.monotonic() < self.quiet_until:
                        continue
                    sure = True
                    await self._detect(pid, p, rate, f"threshold {p['threshold']:g}")
                if self.lstream is None:
                    return True
                # The second check: what only the willing spotter heard goes to speech-to-text.
                self._keep(audio, rate)
                self.lstream.accept_waveform(rate, audio)
                while self.willing.is_ready(self.lstream):
                    self.willing.decode_stream(self.lstream)
                    pid = self.willing.get_result(self.lstream)
                    if not pid:
                        continue
                    self.willing.reset_stream(self.lstream)
                    p = self.listen.get(pid)
                    if sure or p is None or time.monotonic() < self.lquiet_until:
                        continue
                    if not second_check(p):
                        continue              # a bare name like "Juno" wakes only when the first spotter is sure
                    if testing:               # the stretch's own words decide, in _report
                        self.hits.append((self.samples / rate, pid, "willing"))
                        continue
                    self.lquiet_until = time.monotonic() + QUIET_S
                    pcm = float_to_pcm([x for a in self.recent for x in a])
                    if switch_on(state, "wake_at_once"):
                        # 7 Dec: wake at once and check alongside. Waiting for the check (0.08-0.20 s) lost the start
                        # of a command said in one breath after the name: Home Assistant streamed it here meanwhile.
                        wake, levels = wake_id(pid), self.gain.numbers()
                        if await self._detect(pid, p, rate, "unconfirmed, second check alongside", wake):
                            import asyncio
                            task = asyncio.ensure_future(self._confirm(pid, p, pcm, rate, wake, levels))
                            checks.add(task)
                            task.add_done_callback(checks.discard)
                        continue
                    # Speaker test "wake_at_once" off: as before 7 Dec, the second check first, then the wake.
                    started = time.monotonic()
                    words = await check(spotter.check_address, pcm, rate)
                    took = time.monotonic() - started
                    if words is not None and heard_name(words, p["phrase"], switch_on(state, "name_near_miss")):
                        await self._detect(pid, p, rate, f"second check, {took:.2f} s")
                    else:
                        maybes[pid] = time.monotonic()
                        note("maybe", pid, self.gain.numbers(), answered=words is not None)
                        self._turned_down(pcm, rate, p, words, took, None if words is None else False)
                        print(f"maybe {p['phrase']!r}: {'no answer from speech-to-text' if words is None else 'not the name'} "
                              f"({took:.2f} s); {self.gain.levels()}", flush=True)
                return True
            if AudioStop.is_type(event.type):
                if not self.detected:
                    await self.write_event(NotDetected().event())
                self.stream = None
                self._flush_fill()
                self.ring.clear()
                return True
            return False                     # nothing else is answered

    return Handler


def main() -> int:
    import asyncio
    from functools import partial
    from wyoming.server import AsyncServer

    try:
        import onnxruntime
        onnxruntime.disable_telemetry_events()
    except Exception:
        pass
    state = os.environ.get("WAKE_STATE", "/state")
    spotter = Spotter(os.environ.get("WAKE_MODEL", "/model"), os.path.join(state, NAMES_FILE),
                      threads=int(os.environ.get("WAKE_THREADS", "1")))
    spotter.refresh()
    port = int(os.environ.get("WAKE_PORT", str(PORT)))

    if drop_old_test_log(state):
        print(f"wake words: deleted an old {TEST_LOG} (test mode keeps nothing on disk now)", flush=True)
    rows = TestLog()

    async def tidy() -> None:
        while True:
            tidy_test(state, rows)
            await asyncio.sleep(5)

    async def read_rows(reader, writer) -> None:
        try:
            if tidy_test(state, rows):
                for r in rows.rows():
                    writer.write((json.dumps(r) + "\n").encode())
            await writer.drain()
        finally:
            writer.close()

    async def run() -> None:
        handler = make_handler(spotter, os.path.join(state, HEARD_FILE), test_rows=rows)
        server = AsyncServer.from_uri(f"tcp://0.0.0.0:{port}")
        await asyncio.start_server(read_rows, "127.0.0.1", TEST_READ_PORT)   # inside the container only
        asyncio.ensure_future(tidy())
        print(f"wake words: listening on {port}", flush=True)
        await server.run(partial(handler))

    asyncio.run(run())
    return 0


def print_test_log() -> int:
    """``python /app/wake.py --test-log`` (in the container): test mode's rows, one JSON line each, from memory."""
    import socket
    data = b""
    try:
        with socket.create_connection(("127.0.0.1", TEST_READ_PORT), timeout=5) as s:
            while True:
                got = s.recv(65536)
                if not got:
                    break
                data += got
    except OSError as e:
        print(f"wake words are not running here: {e}", file=sys.stderr)
        return 1
    sys.stdout.write(data.decode() or "(nothing: test mode is off, or nothing was heard yet)\n")
    return 0


if __name__ == "__main__":
    sys.exit(print_test_log() if "--test-log" in sys.argv[1:] else main())
