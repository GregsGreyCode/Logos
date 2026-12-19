"""A doorman in front of the local model server (llama-swap, or LM Studio).

When the model server is off, or its machine is busy with something else, that machine
usually drops connections without a word. The model gateway then waits out its full
request timeout (fifteen minutes, sized for long replies) and the agent sits silent.

This small proxy stands between the gateway and the model server. It gives the server
three seconds to accept the connection. If it does, the request and its streamed reply
pass straight through, however long the reply takes. If it does not, the guard tries again
every five seconds for up to a minute (story D1: the model being reloaded, or the server just closed),
and only then gives the caller a plainly worded 503, so the agent can tell the person.

The server runs several requests side by side in one shared context. When they do not fit
together it refuses one with "Context size has been exceeded", inside an otherwise normal
reply. The guard holds a reply's headers until its first bytes arrive; if those are that
refusal, it waits and sends the request again, within the same minute. A request that really
is too large still fails after that, and hermes then shortens the conversation itself.

Several agents share the one model. Two replies at once split the server's one window between its
slots and both slow down on one GPU, so since 4 Dec the model runs one reply at a time
(:data:`SLOTS`, llama-server ``--parallel 1``) and each agent gets nearly the whole window
(``local_models.auto_context``). Chat requests wait their turn in a queue (:class:`Gate`): a question
from the house speaker first, then people's messages in the order they came, then scheduled work
(consolidation, digests, noticeboard checks) and sub-agents' requests (:func:`sub_of`) together, in the order
they came. Nothing is cut short for the speaker: it goes next.
The nightly model test's requests (:data:`TEST`: the test agents named in GUARD_TEST_AGENTS, and anything sent under
:data:`TEST_PATH`, passed on as sent, or under its :data:`TEST_AGENT` door, given the model profile as an agent's
request is) go last and never move up: every request of the household is ahead of them, a test request that
has the model is cut once a household request has waited :data:`TEST_YIELD` seconds behind it, one whose caller hung
up is taken out of the line, and ``POST /guard/drop`` clears them all when the test ends. The other way round, by
the owner's choice and for a window he sets: ``POST /guard/hold`` gives the test the model to itself (:class:`Hold`:
the household's requests are refused at once with a 503 ``model_busy`` their agents park and do later
(:data:`BUSY_CODE`; an agent made before 11 Dec waits in the line instead), the house speaker is told at once, and a
hold nobody says again for two minutes is released). The same refusal goes to a household request that has waited
:data:`LINE_BOUND` in the line, so its caller parks it rather than giving up on it. The test also says which model
it is running (with the hold, or ``POST /guard/test-model`` for a candidate when it gives way): a request that names
no agent and asks for exactly that model is the test's too (:data:`TEST_MODEL_PATH`: its agent's own side calls).
A request that has waited :data:`AGE_BUMP` seconds moves up one place in that order (scheduled work
joins people's messages, by arrival), so nothing waits for ever. If the model server still runs
several slots the guard still sends one reply at a time; only a request that has waited
:data:`MAX_QUEUE_WAIT` may then go in beside another (the server has the room), and the Models page
says to set ``--parallel 1``. Each request's wait and duration is logged as one JSON line, and
``/guard/health`` shows the queue and who is waiting.

The house speaker's first question used to wait some 35 seconds while the model read the Household
agent's instructions (about 24,000 tokens) afresh. So the guard keeps the latest house-speaker
request's instructions in memory (its system message and tools, never what was said) and every
:data:`WARM_EVERY` seconds, when nothing else is running, sends them again with a one-character
question and a one-token answer (:class:`Warmer`). The server then still holds them when someone
speaks. It takes 0.1 to 1 s when they are still held, and adds nothing to any conversation.

Apart from that it keeps nothing (the log line of a named agent's chat says how big the parts of its prompt are, never
what they say: :func:`prompt_shape`), and changes the traffic as each model's profile says (:class:`Profiles`,
docs/model-profiles.md, 15 Dec): a ``reasoning_effort`` level the model cannot take becomes one it can
(:func:`fix_reasoning`), a chat request gets the model's sampling where it sets none (:func:`add_presence_penalty`: for
most models a presence penalty against thinking that loops), and a tool call the model wrote as text becomes a real one
(:func:`parse_tool_text`, :class:`Healer`). A house-speaker
turn Logos marked short gets only its own short prompt and the speaker's tools (:func:`short_for_speaker`). Stdlib only;
runs in the ``logos-model-guard`` container (see :mod:`gateway.model_gateway`).
"""
from __future__ import annotations

import http.client
import itertools
import fnmatch
import json
import re
import os
import socket
import sys
import hashlib
import threading
import time
import zlib
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HOP = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailers",
       "transfer-encoding", "upgrade", "host", "content-length"}
HEALTH_PATH = "/guard/health"
CANCEL_PATH = "/guard/cancel"           # POST {"id"}: stop a running or waiting request (the dashboard; no sandbox may)
DROP_PATH = "/guard/drop"               # POST {"who": "test"}: stop every running and waiting request of the model test
# What the person reads when a reply cannot be written (story D2: the agent answers later by itself).
OFF_MESSAGE = ("I can't answer right now: the AI computer is off. "
               "I'll reply here as soon as it's back on.")


OPTIONS_TTL = 600.0                     # how long a model's reasoning options are remembered
OPTIONS_UNKNOWN_TTL = 5.0               # a model with no options known yet (just swapped in) is asked about this soon
WAIT = 60.0                             # how long a request may wait for the model server (D1)
KNOWN_OFF = 120.0                       # after a full wait in vain: answer "off" at once for this long
RETRY_EVERY = 5.0
HEALTH_PROBE = 1.0                      # seconds: /guard/health answers well inside its callers' 3 s
FULL = b"Context size has been exceeded"  # LM Studio: the shared context is in use by other requests


# ── keeping the model loaded at its window ──────────────────────────────────

class Loader:
    """Loads a model at the window Logos chose for it, before LM Studio loads it by itself.

    LM Studio loads a model that a request names but that is not loaded ("just in time") with its
    own defaults: on 23 Nov qwen came back at its full 262,144-token window, beside the copy being
    loaded at 96,512, after qwen was unloaded for a test. So, for each model in ``windows`` (the
    agents' ``load_context_length``, from GUARD_LOAD):

    - not loaded: the guard loads it once at its window; other requests wait for that load;
    - one copy loaded at that window or bigger: left alone, whatever settings it was loaded with
      (28 Nov: a copy he loaded himself at 135,168 with his own KV-cache quantisation was
      being replaced at 96,512 on every request);
    - two or more copies: the biggest is kept when it is big enough, the others unloaded;
    - loaded smaller than its window: reloaded at its window, but only when no other reply is
      running through the guard (``alone``), so nothing is cut off;
    - anything failing: the request goes on as before, and LM Studio does what it would have done.
    """

    CHECK_EVERY = 5.0                        # seconds a look at what is loaded is trusted

    def __init__(self, host: str, port: int, windows: dict, log=print, timeout: float = 600.0,
                 clock=time.monotonic):
        self.host, self.port, self.windows, self.log, self.timeout, self.clock = host, port, dict(windows or {}), log, timeout, clock
        self.lock = threading.Lock()
        self.seen = {"at": -1e9, "loaded": {}}

    def _call(self, method: str, path: str, body=None, timeout: float = 10.0):
        conn = http.client.HTTPConnection(self.host, self.port, timeout=timeout)
        try:
            conn.request(method, path, body=json.dumps(body).encode() if body is not None else None,
                         headers={"Content-Type": "application/json"} if body is not None else {})
            r = conn.getresponse()
            data = r.read()
            if r.status >= 400:
                raise OSError(f"{path}: {r.status} {data[:200]!r}")
            return json.loads(data or b"{}")
        finally:
            conn.close()

    def is_swap(self) -> bool:
        """llama-swap (docs/llama-swap.md) loads each model with its own config file's settings:
        nothing for the guard to load, reload or trim. Asked once, after the server first answers."""
        if getattr(self, "_swap", None) is None:
            try:
                self._swap = "running" in (self._call("GET", "/running", timeout=4) or {})
            except OSError as e:
                if "404" not in str(e):
                    return False                 # not answering: ask again next time
                self._swap = False
            except (ValueError, http.client.HTTPException):
                self._swap = False
        return self._swap

    def loaded(self, fresh: bool = False) -> dict:
        """model -> [(instance id, window)], from LM Studio's own list."""
        if fresh or self.clock() - self.seen["at"] > self.CHECK_EVERY:
            data = self._call("GET", "/api/v1/models")
            self.seen = {"at": self.clock(), "loaded": {
                str(m.get("key")): [(str(i.get("id")), int((i.get("config") or {}).get("context_length") or 0))
                                    for i in (m.get("loaded_instances") or [])]
                for m in data.get("models", []) if isinstance(m, dict) and m.get("loaded_instances")}}
        return self.seen["loaded"]

    def ensure(self, model: str, alone: bool) -> str:
        """What was done: "", "loaded", "reloaded", "trimmed" or "failed"."""
        # LM Studio's own key; also as the agents name it to the gateway ("lm-studio/qwen/…"),
        # in case it arrives with that prefix.
        model = next((k for k in self.windows if model == k or model.endswith("/" + k)), model)
        window = self.windows.get(model)
        if not window or self.is_swap() or getattr(self, "_plain", False):
            return ""

        def fine(have) -> bool:
            return len(have) == 1 and have[0][1] >= window

        try:
            have = self.loaded().get(model, [])
            if have and (fine(have) or not alone):
                return ""
            with self.lock:
                have = self.loaded(fresh=True).get(model, [])
                if have and (fine(have) or not alone):
                    return ""                    # another request has just seen to it
                biggest = max(have, key=lambda h: h[1]) if have else None
                if biggest and biggest[1] >= window:
                    for inst, _ in have:         # keep the copy someone chose; drop the extras
                        if inst != biggest[0]:
                            self._call("POST", "/api/v1/models/unload", {"instance_id": inst}, timeout=120)
                    self.loaded(fresh=True)
                    self.log(json.dumps({"event": "model_extra_copies_unloaded", "model": model, "kept": biggest[1],
                                         "was": [w for _, w in have], "at": time.strftime("%Y-%m-%d %H:%M:%S")}), flush=True)
                    return "trimmed"
                for inst, _ in have:
                    self._call("POST", "/api/v1/models/unload", {"instance_id": inst}, timeout=120)
                self._call("POST", "/api/v1/models/load", {"model": model, "context_length": int(window),
                           "flash_attention": True, "offload_kv_cache_to_gpu": True}, timeout=self.timeout)
                self.loaded(fresh=True)
                what = "reloaded" if have else "loaded"
                self.log(json.dumps({"event": f"model_{what}", "model": model, "window": int(window),
                                     "was": [w for _, w in have], "at": time.strftime("%Y-%m-%d %H:%M:%S")}), flush=True)
                return what
        except (OSError, ValueError, http.client.HTTPException) as e:
            if "/api/v1/models: 404" in str(e):
                # Neither LM Studio nor llama-swap (plain llama.cpp: 12 Dec, a clean install logged model_load_failed on
                # every request): it serves the model it was started with and has nothing to load. Said once, as
                # `scripts/logos-agent up` says it (agent_runtime), then left alone.
                self._plain = True
                self.log(json.dumps({"event": "model_server_plain", "note": "not LM Studio or llama-swap: nothing is "
                                     "loaded from here; it serves the model it was started with"}), flush=True)
                return ""
            self.log(json.dumps({"event": "model_load_failed", "model": model, "error": str(e)[:200]}), flush=True)
            return "failed"


def is_streamed(body: bytes) -> bool:
    try:
        return bool((json.loads(body or b"{}") or {}).get("stream"))
    except (ValueError, AttributeError):
        return False


def model_of(body: bytes) -> str:
    try:
        return str((json.loads(body or b"{}") or {}).get("model") or "")
    except (ValueError, AttributeError):
        return ""


# ── the queue ────────────────────────────────────────────────────────────────

SLOTS = 1                    # replies at once (GUARD_SLOTS overrides); never more than the server's own slots
MAX_QUEUE_WAIT = 300.0       # seconds; then it goes anyway (Bifrost gives up on a silent stream after 900)
REPLY_RESERVE = 8192         # tokens kept for the reply (thinking included) when the request sets no max
BYTES_PER_TOKEN = 3.5        # a deliberately high estimate: JSON and tool schemas are dense
CRON_MARK = b"You are running as a scheduled cron job"
SPEAKER, PERSON, SCHEDULED = -1, 0, 1     # lower goes first
# The nightly model test (docs/model-testing-ground.md). 11 Dec: a slow candidate's requests stood in the line as
# people's messages, their callers long gone (given up at 900 s and asked again), and each still took the model for
# minutes when its turn came: the household's scheduled work waited 75 to 150 minutes behind them, and the backlog
# went on swapping the candidate in after the test was stopped. So a test request is its own kind, behind everything
# of the household's, and never moved up by waiting.
TEST = 2
TEST_PATH = "/test"          # a request sent under this path is the test's (scripts/logos-eval --via); passed on unchanged
# The test's other door (16 Dec): its suites that call the model directly (group chat, mail) under ``/test/agent/v1``
# are still the test's (behind the household, droppable, held model, never counted as household use) but get the model
# profile's treatment as a real agent's request does (reasoning levels, sampling, loop watch, healing tool calls
# written as text), and the test's with-and-without version of a fix (TEST_FIXES_PATH): by its path it can only be the
# test's. The speed suite and the screening's figures stay on the plain door: they measure the model server itself.
TEST_AGENT = "/agent"        # under TEST_PATH: ``/test/agent/v1/chat/completions``
TEST_YIELD = 90.0            # seconds a household request waits behind a running test request before that one is cut
                             # (GUARD_TEST_YIELD): most test replies end by themselves well inside it; the speaker: at once
SPEAKER_MAX_WAIT = 5.0       # a house-speaker question waits at most this long, then runs alongside if a slot is free (GUARD_SPEAKER_MAX_WAIT)
RECENT = 40                  # finished requests kept for the Models page's "what held the model"
AGE_BUMP = 300.0             # seconds waited per step up the order (GUARD_AGE_BUMP); never above people's messages
WHO = {-1: "speaker", 0: "person", 1: "scheduled", 2: "test"}
RECENT_KEEP_S = 24 * 3600    # finished requests are forgotten after a day
RECENT_FILE = "recent.json"  # in GUARD_STATE: the same RECENT rows, so a restart (every deploy) does not empty "Done"


def load_recent(folder: str, now: float = None) -> list:
    """The finished requests kept before a restart: at most RECENT, none older than a day. [] on any trouble."""
    if not folder:
        return []
    now = time.time() if now is None else now
    try:
        with open(os.path.join(folder, RECENT_FILE), encoding="utf-8") as f:
            rows = json.load(f)
    except (OSError, ValueError):
        return []
    kept = [r for r in rows if isinstance(r, dict) and isinstance(r.get("ended"), (int, float))
            and 0 <= now - r["ended"] < RECENT_KEEP_S] if isinstance(rows, list) else []
    # Their ids were another run's tickets: negative here, so they never meet a new request's.
    return [{**r, "id": -(i + 1)} for i, r in enumerate(kept[-RECENT:])]


def keep_recent(folder: str, recent: list) -> None:
    """Whose, what kind, how long and how big: never text (as the rows themselves). Never fails a request."""
    if not folder:
        return
    try:
        # A temporary file of this thread's own: two requests ending at once each write a whole file (one shared
        # name let them write into each other's, and the next start read a broken file as no rows at all).
        path = os.path.join(folder, RECENT_FILE)
        tmp = f"{path}.{threading.get_ident()}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(recent[-RECENT:], f)
        os.replace(tmp, path)
    except OSError:
        pass


# ── the model test on its own (11 Dec) ──────────────────────────────────────────────────────
# By day the owner gives the test a window in which it has the model to itself ("using up that downtime"): nothing
# of the household's runs. A request whose agent can park it is refused at once and done when the hold ends (see
# BUSY_CODE below); one that cannot waits in the line, neither run nor dropped, and goes then. The test's requests
# run freely and are not cut for them. A hold has an end time and can never outlast HOLD_MAX from when it began, however
# often it is set again. It also ends when whoever set it stops saying so: the test sets it again every minute, and a
# hold not set again for HOLD_WATCHDOG is released, so a test that died can never leave the household without its
# agents. Kept in GUARD_STATE too, so a restart of the guard (a deploy) does not drop it.
HOLD_PATH = "/guard/hold"               # POST {"until": epoch, "by": "test", "says": "14:00", "model": id}; DELETE (or POST {"release": true})
HOLD_MAX = 12 * 3600.0                  # seconds a hold may last from when it began
HOLD_WATCHDOG = 120.0                   # seconds without being set again before it is released (GUARD_HOLD_WATCHDOG)
HOLD_FILE = "hold.json"
_HOLD_SAYS = re.compile(r"[0-2]?\d:[0-5]\d\Z")   # the end as a clock time, in the household's own time zone

# Whose a request is, the guard reads from the agent's name in its instructions (agent_of). The test's bench agent
# also sends requests that carry no name: hermes's own side calls (its summarising and command-safety helpers, some
# 8,600 tokens each). 11 Dec, the first test on its own: the guard took those for the household's, held them, their
# caller gave up after 5 s and asked again, for as long as the turn lasted: a check of 193 s took 641 s. So the test
# says which model it is running now (with the hold, and at each change of model), and a chat request that names no
# agent, is not the house speaker's and asks for exactly that model is the test's. Only the test asks for a candidate.
# While it runs the household's own model during a hold, the household's unnamed requests (Logos's own small calls)
# pass too: they need no swap. With no hold (the test gives way), the test names a model only while it is NOT the
# household's (TEST_MODEL_PATH): for the household's own model the two cannot be told apart, and stay a person's.
TEST_MODEL_PATH = "/guard/test-model"   # POST {"model": id} ("" or null: none); said again every minute
TEST_MODEL_KEEP = 120.0                 # seconds it is believed without being said again
LOCAL_PREFIX = "lm-studio/"             # the model gateway's name for the local provider (model_gateway.LOCAL_PROVIDER)


def plain_model(model) -> str:
    """A model id as the model server names it: the agents give it to the model gateway with its provider first
    ("lm-studio/example/model-a"), and the gateway passes it on without ("example/model-a")."""
    model = str(model or "").strip() if isinstance(model, str) else ""
    return (model[len(LOCAL_PREFIX):] if model.startswith(LOCAL_PREFIX) else model)[:200]


class TestModel:
    """The model a test that gives way says it is running now (see above), forgotten ``keep`` seconds after it was
    last said: a test that died leaves nothing behind."""
    __test__ = False                      # (not a pytest class, whatever its name)

    def __init__(self, clock=time.monotonic, keep: float = TEST_MODEL_KEEP):
        self.clock, self.keep, self.lock = clock, keep, threading.Lock()
        self.model, self.at = "", 0.0

    def set(self, model) -> str:
        with self.lock:
            self.model, self.at = plain_model(model), self.clock()
            return self.model

    def get(self) -> str:
        with self.lock:
            if self.model and self.clock() - self.at > self.keep:
                self.model = ""
            return self.model


# The model test's with-and-without proof of one fix (15 Dec, docs/model-improvement.md): the test runs a model twice,
# once with a fix and once without, and tells the guard which version of that fix its own requests get. Only the
# bench agent's own requests, named (a test agent's name), see it: never one that names no agent, which during a hold
# may be the household's own small calls for the same model, and never the household's. ``applied``: how many requests
# got this version since it was set, so the test can tell a run had it. Forgotten TEST_MODEL_KEEP seconds after it was
# last said.
TEST_FIXES_PATH = "/guard/test-fixes"   # POST {"model": id, "fixes": [{"id", "does", "on", "settings", "models"}]}; no fixes: none
FIX_DOES = ("sampling", "presence_penalty", "reasoning_levels", "loop_watch", "image_tokens", "heal_tool_calls")


def clean_test_fixes(fixes) -> list:
    """The fix entries a test may give (see TEST_FIXES_PATH), or ValueError."""
    if fixes in (None, []):
        return []
    if not isinstance(fixes, list) or len(fixes) > 8:
        raise ValueError("fixes must be a list of at most 8")
    out = []
    for f in fixes:
        if not isinstance(f, dict) or not isinstance(f.get("id"), str) or not f["id"] or f.get("does") not in FIX_DOES \
                or not isinstance(f.get("on"), bool) or not isinstance(f.get("settings", {}), dict) \
                or not isinstance(f.get("models", []), list):
            raise ValueError("each fix needs id, does, on, and settings and models if given")
        out.append({"id": f["id"][:80], "does": f["does"], "on": f["on"], "settings": dict(f.get("settings") or {}),
                    "models": [str(m)[:200] for m in f.get("models") or []]})
    return out


class TestFixes:
    """The fixes a test running one model gives its own requests (see TEST_FIXES_PATH)."""
    __test__ = False

    def __init__(self, clock=time.monotonic, keep: float = TEST_MODEL_KEEP):
        self.clock, self.keep, self.lock = clock, keep, threading.Lock()
        self.model, self.fixes, self.at, self.applied = "", [], 0.0, 0

    def set(self, model, fixes) -> dict:
        fixes = clean_test_fixes(fixes)
        with self.lock:
            model = plain_model(model) if fixes else ""
            if (model, fixes) != (self.model, self.fixes):    # said again as it was: the count goes on
                self.applied = 0
            self.model, self.fixes, self.at = model, fixes, self.clock()
            return self.view_locked()

    def hit(self, model) -> None:
        """One more request got this version (see applied)."""
        with self.lock:
            if self.model and plain_model(model) == self.model:
                self.applied += 1

    def view_locked(self) -> dict:
        return {"model": self.model, "fixes": [f["id"] + (":on" if f["on"] else ":off") for f in self.fixes],
                "applied": self.applied} if self.model else {}

    def view(self) -> dict:
        self.get(self.model)
        with self.lock:
            return self.view_locked()

    def get(self, model):
        """The test's fixes for a request asking for ``model``, or None."""
        with self.lock:
            if self.model and self.clock() - self.at > self.keep:
                self.model, self.fixes, self.applied = "", [], 0
            return list(self.fixes) if self.model and plain_model(model) == self.model else None


class Hold:
    """The one hold on the model (see above): ``{"until", "by", "since", "says", "model"}`` or nothing. ``model``:
    the one the test is running now ("" when it has not said), see :func:`plain_model`."""

    def __init__(self, folder: str = "", wall=time.time, clock=time.monotonic, max_s: float = HOLD_MAX,
                 watchdog: float = HOLD_WATCHDOG, log=print, changed=None):
        self.folder, self.wall, self.clock, self.max_s, self.watchdog, self.log = folder, wall, clock, max_s, watchdog, log
        self.changed = changed            # called, outside the lock, whenever a hold begins or ends
        self.lock = threading.Lock()
        self.now = self._load()

    def _load(self):
        """The hold kept before a restart, when its time has not come. Whoever set it has HOLD_WATCHDOG from now to
        say so again."""
        if not self.folder:
            return None
        try:
            with open(os.path.join(self.folder, HOLD_FILE), encoding="utf-8") as f:
                h = json.load(f)
            until, since = float(h["until"]), float(h["since"])
        except (OSError, ValueError, KeyError, TypeError):
            return None
        if not self.wall() < until <= since + self.max_s:
            return None
        return {"until": until, "since": since, "by": str(h.get("by") or "")[:40], "says": str(h.get("says") or "")[:5],
                "model": plain_model(h.get("model")), "asserted": self.clock()}

    def _keep(self) -> None:
        if not self.folder:
            return
        path = os.path.join(self.folder, HOLD_FILE)
        try:
            if self.now is None:
                os.remove(path)
            else:
                with open(path + ".tmp", "w", encoding="utf-8") as f:
                    json.dump({k: self.now[k] for k in ("until", "since", "by", "says", "model")}, f)
                os.replace(path + ".tmp", path)
        except OSError:
            pass

    def _live(self):
        """(lock held) The hold, ended here when its time has come or nobody set it again. ``(hold, ended)``."""
        h = self.now
        if h is None:
            return None, False
        why = ("its time came" if self.wall() >= h["until"] else
               f"not set again for {self.watchdog:.0f} s: whoever set it is gone" if self.clock() - h["asserted"] > self.watchdog else "")
        if not why:
            return h, False
        self._end(why)
        return None, True

    def _end(self, why: str) -> None:
        h, self.now = self.now, None
        self._keep()
        self.log(json.dumps({"event": "hold_ended", "at": time.strftime("%Y-%m-%d %H:%M:%S"), "by": h["by"], "why": why,
                             "held_s": round(self.wall() - h["since"])}), flush=True)

    def _tell(self) -> None:
        if self.changed is not None:
            try:
                self.changed()
            except Exception:
                pass

    def set(self, until, by: str = "test", says: str = "", model=None):
        """Begin the hold, or say it again (a new end time is taken; the 12 hours count from when it began).
        ``model``: the one the test is running now ("": none; None: as it was). The hold as :meth:`view`, or None
        when ``until`` is not a time still to come."""
        try:
            until = float(until)
        except (TypeError, ValueError):
            return None
        with self.lock:
            h, ended = self._live()
            now = self.wall()
            if not until > now:
                out = None
            else:
                since = h["since"] if h else now
                new = h is None
                self.now = {"until": min(until, since + self.max_s), "since": since, "by": " ".join(str(by or "test").split())[:40],
                            "says": says if isinstance(says, str) and _HOLD_SAYS.match(says) and until <= since + self.max_s else "",
                            "model": plain_model(model) if model is not None else h["model"] if h else "",
                            "asserted": self.clock()}
                if new or any(h[k] != self.now[k] for k in ("until", "says", "model")):
                    self._keep()
                if new:
                    self.log(json.dumps({"event": "hold", "at": time.strftime("%Y-%m-%d %H:%M:%S"), "by": self.now["by"],
                                         "for_s": round(self.now["until"] - now)}), flush=True)
                ended = ended or new
                out = self._view(self.now)
        if ended:
            self._tell()
        return out

    def release(self, why: str = "released") -> bool:
        with self.lock:
            h, ended = self._live()
            if h is not None:
                self._end(why)
        if h is not None or ended:
            self._tell()
        return h is not None

    def left(self) -> float:
        """Seconds until the hold ends by itself (its time, or the watchdog); 0 when there is none."""
        with self.lock:
            h, ended = self._live()
            out = max(0.001, min(h["until"] - self.wall(), self.watchdog - (self.clock() - h["asserted"]))) if h else 0.0
        if ended:
            self._tell()
        return out

    def model(self) -> str:
        """The model the test said it is running, while the hold is on; "" otherwise."""
        with self.lock:
            h, ended = self._live()
            out = h["model"] if h else ""
        if ended:
            self._tell()
        return out

    def _view(self, h: dict) -> dict:
        return {"until": h["until"], "since": h["since"], "by": h["by"], "says": h["says"], "left_s": max(0, round(h["until"] - self.wall())),
                **({"model": h["model"]} if h.get("model") else {})}

    def view(self):
        with self.lock:
            h, ended = self._live()
            out = self._view(h) if h else None
        if ended:
            self._tell()
        return out


def hold_said(hold) -> str:
    """What the house speaker hears while the model is held: short and plain."""
    says = (hold or {}).get("says")
    return f"The model is being tested until {says}." if says else "The model is being tested. Ask again later."


# ── "busy": work its caller parks and does later (11 Dec) ─────────────────────────────────────
# Until now an agent's work survived one failure only, the model server being off (``model_server_off``: the
# logos-waitlist plugin parks the message and re-sends it, rerun_after_outage.py reruns the job). A request the model
# was merely not free for (a hold of hours; a long line) waited until its caller gave up (the model gateway, after
# 15 minutes of silence; hermes asks a few times more), and then the message was not answered and the job not run.
# So the guard refuses such a request with a second 503 its caller parks in the same way:
#
#   {"error": {"code": "model_busy", "type": "model_busy_testing" | "model_busy_line", "reason": "testing" | "line",
#              "until": <epoch seconds or null>, "says": "14:00" | "", "message": <plain words>}}
#
# - ``testing``: the model is held for the model test (:class:`Hold`). Refused at once.
# - ``line``: it has waited LINE_BOUND in the line (time held not counted). 10 minutes: well inside the 15 the model
#   gateway gives a silent request, so the refusal always arrives before the caller has gone, and long enough that
#   an ordinary wait behind one long reply (the longest lately: 3 to 6 minutes) is never refused.
#
# Only to a caller that can park: an agent whose instructions carry PARKS_MARK, which Logos writes into SOUL.md at
# the same moment it copies the plugin that understands the refusal (gateway/agent_runtime.py ``up``). An agent made
# before this has neither: its plugin would take an unknown 503 for an overloaded provider, ask three times more and
# tell the person to "add a backup provider", which is worse than waiting, so it waits in the line exactly as
# before. So does a request that names no agent, and a sub-agent's (its failure would only fail a step of a turn).
# The house speaker is answered at once either way (:class:`Held`).
BUSY_CODE = "model_busy"
BUSY_TESTING, BUSY_LINE = "testing", "line"
LINE_BOUND = 600.0            # seconds a household request waits in the line before it is refused to be parked (GUARD_LINE_BOUND)
LINE_FREE = 120.0             # the model is "free" for parked work again once nothing of the household's has waited this long
PARKS_MARK = "<!-- logos:parks -->"     # in an agent's SOUL.md when its plugin parks a ``model_busy`` (agent_runtime.PARKS_MARK)
BUSY_TESTING_SAID = "I can't answer right now: the model is being tested{until}. I'll answer when it's done."
BUSY_LINE_SAID = "I can't answer right now: the model is busy. I'll answer when it's free."


def busy_said(reason: str, says: str = "") -> str:
    """The plain words of the refusal (the plugin has the same, for the chat)."""
    if reason == BUSY_TESTING:
        return BUSY_TESTING_SAID.format(until=f" until {says}" if says else "")
    return BUSY_LINE_SAID


def busy_body(reason: str, until=None, says: str = "") -> bytes:
    return json.dumps({"error": {"message": busy_said(reason, says), "type": f"{BUSY_CODE}_{reason}", "code": BUSY_CODE,
                                 "reason": reason, "until": until, "says": says or ""}}).encode()


def parks(body: bytes) -> bool:
    """Whether the agent this chat request is for parks a ``model_busy`` (PARKS_MARK in its instructions: only a
    system message counts, never the same words in what someone wrote)."""
    if PARKS_MARK.encode() not in (body or b""):
        return False
    try:
        messages = json.loads(body).get("messages") or ()
    except (ValueError, TypeError, AttributeError):
        return False
    for m in messages:
        if not isinstance(m, dict) or m.get("role") not in ("system", "developer"):
            continue
        content = m.get("content")
        if isinstance(content, list):
            content = " ".join(str(p.get("text") or "") for p in content if isinstance(p, dict))
        if PARKS_MARK in str(content or ""):
            return True
    return False


# A sub-agent's request (9 Dec; hermes's delegate_task, docs/subagents.md): a child run started by an agent's turn.
# hermes sends the child's requests with whatever ``delegation.request_overrides`` says, and Logos writes
# ``user: "logos-sub:<the agent's name>"`` there (gateway/agent_runtime.py), so the mark is Logos's own and not
# hermes's wording; the model gateway passes ``user`` on. A child's instructions do not carry the agent's name
# (hermes gives it none of SOUL.md), so the name comes from the mark too.
# In the queue it stands with scheduled work, in order of arrival: behind the house speaker and every person's
# message, however many requests a child makes (up to 20 each), and moved up by waiting like a scheduled job, so
# neither starves the other. Not below scheduled work: a person is often waiting on the turn that started it.
SUB_MARK = "logos-sub"
SUB = "sub"                   # the kind shown for it (``who``); its place in the line is SCHEDULED's


# ── model profiles (15 Dec, docs/model-profiles.md) ─────────────────────────────────────────
# What the guard does for a model (its sampling, presence penalty, thinking levels, loop watch, the cost of a picture,
# healing tool calls written as text) comes from the model profiles (infra/model-profiles/*.yaml), with the owner's
# switches applied. gateway/model_profiles.py writes them as one JSON file (this guard reads no YAML), mounted at
# GUARD_PROFILES; the guard looks at the file's time every PROFILES_CHECK seconds and reads it again when it changed,
# so a switch takes effect within seconds, without a restart. With no file (a guard started by hand) the repo's
# profiles are read when this runs from the repo, else :func:`_builtin`: what the guard did for any model before.
PROFILES_CHECK = 5.0


def _builtin() -> dict:
    return {"order": [["*", "default"]], "profiles": {"default": {
        "sampling": {"thinking": {}, "no_thinking": {}}, "thinking_levels": [], "fixes": [
            {"id": "guard-presence-penalty", "does": "presence_penalty", "on": True,
             "settings": {"presence_penalty": PRESENCE_PENALTY}, "models": []},
            {"id": "guard-loop-watch", "does": "loop_watch", "on": True, "settings": {}, "models": []},
            {"id": "guard-reasoning-levels", "does": "reasoning_levels", "on": True, "settings": {}, "models": []},
            {"id": "image-tokens", "does": "image_tokens", "on": True, "settings": {"tokens": IMAGE_TOKENS}, "models": []}]}}}


def _from_repo():
    """The repo's profiles, no switches (tests, a guard run from a checkout); None when not in the repo."""
    try:
        from gateway import model_profiles
        return model_profiles.compiled(switches={})
    except Exception:
        return None


def model_names(model) -> list:
    """A model id, and without its provider first when it has one ("lm-studio/qwen/qwen4-x")."""
    model = str(model or "")
    return [model] + ([model.split("/", 1)[1]] if model.count("/") >= 2 else [])


class Profiles:
    """The model profiles as the guard uses them: which profile a model has, and its fix that does something."""

    def __init__(self, path: str = "", data: dict = None, clock=time.monotonic, log=print):
        self.path, self.clock, self.log = path or "", clock, log
        self.checked, self.mtime, self.lock = -PROFILES_CHECK, None, threading.Lock()
        self.data = data if data is not None else None
        self.fixed = data is not None
        self.local = threading.local()   # the model test's own fixes for the request this thread serves (over)

    def _fresh(self) -> dict:
        if self.fixed:
            return self.data
        now = self.clock()
        with self.lock:
            if self.data is not None and now - self.checked < PROFILES_CHECK:
                return self.data
            self.checked = now
            if self.path:
                try:
                    mtime = os.stat(self.path).st_mtime_ns
                except OSError:
                    mtime = None
                if mtime is not None and mtime != self.mtime:
                    try:
                        with open(self.path) as f:
                            data = json.load(f)
                        if not isinstance(data, dict) or not isinstance(data.get("profiles"), dict):
                            raise ValueError("no profiles")
                        self.data, self.mtime = data, mtime
                        self.log(json.dumps({"event": "profiles", "at": time.strftime("%Y-%m-%d %H:%M:%S"),
                                             "profiles": sorted(data["profiles"])}), flush=True)
                    except (OSError, ValueError) as e:
                        self.log(json.dumps({"event": "profiles_unread", "error": str(e)[:200]}), flush=True)
                        self.mtime = mtime
            if self.data is None:
                self.data = _from_repo() or _builtin()
            return self.data

    def profile(self, model) -> tuple:
        """(profile id, profile) for a model: the most particular pattern of all profiles that matches."""
        data = self._fresh()
        names = model_names(model)
        for pattern, pid in data.get("order") or []:
            if any(fnmatch.fnmatchcase(n, str(pattern)) for n in names) and pid in data["profiles"]:
                return pid, data["profiles"][pid]
        return "", {}

    def over(self, fixes) -> None:
        """For the request this thread serves now: the model test's own version of some fixes (a list of fix entries,
        each replacing the profile's fix of the same id, or added; None: the profiles as they are). Set only for the
        model test's requests (TEST_FIXES_PATH), so the household's never see it."""
        self.local.over = list(fixes) if fixes else None

    def fix(self, model, does: str):
        """The model's fix that does ``does``, on and for this model ({"id", "settings", ...}), or None."""
        _, prof = self.profile(model)
        names = model_names(model)
        fixes = prof.get("fixes") or []
        over = getattr(self.local, "over", None)
        if over:
            ids = {f.get("id") for f in over}
            fixes = [*over, *[f for f in fixes if f.get("id") not in ids]]
        for f in fixes:
            if f.get("does") != does or not f.get("on"):
                continue
            if f.get("models") and not any(fnmatch.fnmatchcase(n, str(p)) for p in f["models"] for n in names):
                continue
            return f
        return None

    def sampling(self, model, thinking: bool) -> dict:
        _, prof = self.profile(model)
        return dict((prof.get("sampling") or {}).get("thinking" if thinking else "no_thinking") or {})

    def levels(self, model) -> list:
        _, prof = self.profile(model)
        return list(prof.get("thinking_levels") or [])


PROFILES = Profiles(os.environ.get("GUARD_PROFILES", ""))


def use_profiles(data=None, path: str = "") -> Profiles:
    """Set the profiles the guard uses (tests; ``data`` None and no path: the repo's or the built-in ones)."""
    global PROFILES
    PROFILES = Profiles(path, data)
    return PROFILES


# A picture costs the model a fixed number of tokens, whatever the size of its base64 text. On 27 Nov
# two phone screenshots (720x1600, ~118,000 base64 characters each) made a conversation of under 50,000
# tokens look like 119,000, over the 96,512 window, so the queue took it for one that could never
# share the model. hermes measured qwen3.6 at 709 to 1,372 tokens a picture; this is kept above that.
IMAGE_TOKENS = 1600
IMAGE_PARTS = ("image_url", "input_image", "image")


def _pictures(req: dict) -> tuple:
    """(how many pictures the request's messages carry, the bytes their inline data takes)."""
    count = size = 0
    for msg in req.get("messages") or ():
        content = msg.get("content") if isinstance(msg, dict) else None
        for part in content if isinstance(content, list) else ():
            if not isinstance(part, dict) or part.get("type") not in IMAGE_PARTS:
                continue
            count += 1
            url = part.get("image_url")
            url = url.get("url") if isinstance(url, dict) else url
            for data in (url, part.get("source", {}).get("data") if isinstance(part.get("source"), dict) else None):
                if isinstance(data, str):
                    size += len(data)
    return count, size


def image_tokens(model) -> int:
    """What a picture counts for this model (its profile's ``image_tokens`` fix), or 0 with that fix off."""
    f = PROFILES.fix(model, "image_tokens")
    try:
        return int((f.get("settings") or {}).get("tokens") or IMAGE_TOKENS) if f else 0
    except (TypeError, ValueError):
        return IMAGE_TOKENS


def estimate(body: bytes, acted: list = None) -> int:
    """Tokens a chat request may take in the shared window: its prompt plus room for the reply.
    Pictures count :data:`IMAGE_TOKENS` each (the model profile's figure), not their base64 text."""
    try:
        req = json.loads(body)
        reply = int(req.get("max_tokens") or req.get("max_completion_tokens") or REPLY_RESERVE)
        count, size = _pictures(req)
        each = image_tokens(req.get("model")) if count else 0
    except (ValueError, TypeError, AttributeError):
        reply, count, size, each = REPLY_RESERVE, 0, 0, 0
    if count and not each:
        size = 0                     # the fix off: the picture's text counts, as before 27 Nov
    elif count and acted is not None:
        f = PROFILES.fix(req.get("model"), "image_tokens")
        if f:
            acted.append(f["id"])
    return int(max(0, len(body) - size) / BYTES_PER_TOKEN) + count * each + min(reply, REPLY_RESERVE)


def priority(body: bytes) -> int:
    """Someone standing at the house speaker first (27 Nov), then a person's message, then a
    scheduled job's."""
    if CRON_MARK in body:
        return SCHEDULED
    return SPEAKER if WARM_MARK.encode() in body else PERSON


def sub_of(body: bytes):
    """The agent whose sub-agent sent this chat request ("" when the mark names none), or None for any other
    request. Only the request's own top-level ``user`` counts: the same words inside a message mean nothing."""
    if SUB_MARK.encode() not in (body or b""):
        return None
    try:
        user = json.loads(body).get("user")
    except (ValueError, TypeError, AttributeError):
        return None
    if not isinstance(user, str) or not (user == SUB_MARK or user.startswith(SUB_MARK + ":")):
        return None
    return " ".join(user[len(SUB_MARK) + 1:].split())[:60]


#: What every agent's instructions say it is called (gateway/agent_rename.py ``name_section``): the one thing of a
#: request the guard reads to say whose it is (8 Dec, for the queue on the Models page). A name, never what was said.
_CALLED = re.compile(rb"In Logos you are called \*\*((?:[^*\\\n]|\\.){1,120}?)\*\*")


def agent_of(body: bytes) -> str:
    """The agent a chat request is for, by the name its instructions give it; "" when they give none."""
    m = _CALLED.search(body or b"")
    if not m:
        return ""
    try:                                     # the body is JSON: the name as it stands in a JSON string
        return str(json.loads(b'"' + m.group(1) + b'"'))[:60]
    except ValueError:
        return ""


# ── the tool an agent's turn is at (9 Dec) ──────────────────────────────────────────────────
# The chat's "… is thinking" line says what kind of thing the agent is doing ("checking the calendar"). The guard is
# the one place that sees it as it happens, at no cost: the model's reply names the tool it calls, and the agent's
# next request ends with that tool's result. A tool's NAME only: never its arguments, never what came back.
TOOL_MEMORY = 900.0          # seconds a tool is remembered with no further request (a turn that died half-way)
_TOOL_NAME = re.compile(r"[A-Za-z0-9_.\-]{1,80}\Z")
#: A tool call's name in a reply, streamed or whole. Inside a message's text the quotes are escaped, so never a match.
_CALLS = re.compile(rb'"function"\s*:\s*\{\s*"name"\s*:\s*"([A-Za-z0-9_.\-]{1,80})"')
_CALL_CARRY = 160            # bytes kept between chunks: a name cut in two by a chunk's end is still found


def tool_of(body: bytes) -> str:
    """The tool a chat request brings the result of: when its last messages are tool results, the name of the last
    tool the assistant message before them called; "" otherwise (a new message, or nothing to go by)."""
    try:
        msgs = json.loads(body).get("messages")
    except (ValueError, TypeError, AttributeError):
        return ""
    if not isinstance(msgs, list):
        return ""
    i = len(msgs) - 1
    while i >= 0 and isinstance(msgs[i], dict) and msgs[i].get("role") == "tool":
        i -= 1
    if i == len(msgs) - 1 or i < 0 or not isinstance(msgs[i], dict) or msgs[i].get("role") != "assistant":
        return ""
    calls = msgs[i].get("tool_calls")
    last = calls[-1] if isinstance(calls, list) and calls else None
    name = ((last.get("function") or {}).get("name") if isinstance(last.get("function"), dict) else last.get("name")) if isinstance(last, dict) else None
    return name if isinstance(name, str) and _TOOL_NAME.match(name) else ""


# What the tools a request brings back said (9 Dec, the Models page's "Tools": which are used, and which fail). Only
# their names and whether each reported a failure: a result that is JSON with an ``error`` (or ``success: false``),
# or text that starts as an error does. Never the result's text.
_FAILED_TEXT = re.compile(r"^\s*(error\b|failed\b|traceback\b|exception\b|tool .{0,40} (failed|not found))", re.I)
TOOLS_BACK_MAX = 12


def result_failed(content) -> bool:
    if isinstance(content, list):                      # parts: the text ones
        content = " ".join(str(p.get("text") or "") for p in content if isinstance(p, dict))
    if not isinstance(content, str) or not content.strip():
        return False
    text = content.strip()
    if text[:1] == "{":
        try:
            got = json.loads(text)
        except ValueError:
            got = None
        if isinstance(got, dict):
            return bool(got.get("error")) or got.get("success") is False or got.get("ok") is False
    return bool(_FAILED_TEXT.match(text[:200]))


def tools_back(body: bytes) -> tuple:
    """``(names, failed names)`` of the tool results a chat request ends with (the calls of the assistant message
    before them, by their ids); ``([], [])`` for a new message. At most :data:`TOOLS_BACK_MAX`."""
    try:
        msgs = json.loads(body).get("messages")
    except (ValueError, TypeError, AttributeError):
        return [], []
    if not isinstance(msgs, list):
        return [], []
    i = len(msgs) - 1
    while i >= 0 and isinstance(msgs[i], dict) and msgs[i].get("role") == "tool":
        i -= 1
    if i == len(msgs) - 1 or i < 0 or not isinstance(msgs[i], dict) or msgs[i].get("role") != "assistant":
        return [], []
    by_id = {}
    for c in msgs[i].get("tool_calls") or []:
        if isinstance(c, dict):
            f = c.get("function") if isinstance(c.get("function"), dict) else c
            name = f.get("name") if isinstance(f, dict) else None
            if isinstance(name, str) and _TOOL_NAME.match(name):
                by_id[str(c.get("id") or len(by_id))] = name
    names, failed = [], []
    for n, m in enumerate(msgs[i + 1:][:TOOLS_BACK_MAX]):
        name = by_id.get(str(m.get("tool_call_id") or "")) or (m.get("name") if isinstance(m.get("name"), str) and _TOOL_NAME.match(m.get("name")) else None) \
            or (list(by_id.values())[n] if n < len(by_id) else None)
        if not name:
            continue
        names.append(name)
        if result_failed(m.get("content")):
            failed.append(name)
    return names, failed


def offered_tools(body: bytes) -> set:
    """The names of the tools a chat request offers the model."""
    try:
        tools = json.loads(body).get("tools")
    except (ValueError, TypeError, AttributeError):
        return set()
    out = set()
    for t in tools if isinstance(tools, list) else ():
        f = t.get("function") if isinstance(t, dict) and isinstance(t.get("function"), dict) else t
        if isinstance(f, dict) and isinstance(f.get("name"), str):
            out.add(f["name"])
    return out


# ── what a prompt is made of (11 Dec) ───────────────────────────────────────
# The log line of a named agent's chat request says how big the parts of its prompt are, in characters (docs/models-page.md,
# "Fixed prompt size"), so Logos can tell what an agent's fixed prompt is made of and how big a window it needs. Names and
# numbers only, never a word of the prompt. The headers are hermes's own wording (agent image 0.23.1): a header it words
# differently only moves characters into ``rules``; the total stays right.
NAME_MARK = "In Logos you are called **"          # agent_rename.name_section: the persona ends before its line
SEP = "═" * 46                                     # hermes's line around a memory block
PROMPT_MARKS = (("memory", "MEMORY (your personal notes)"), ("memory", "USER PROFILE (who the user is)"),
                ("skills", "## Skills (mandatory)"), ("other", "# Project Context"), ("other", "Conversation started:"))
# The tool servers Logos gives an agent (agent_runtime.config_text; a test keeps them equal), longest name first.
MCP_SERVERS = ("homelab_alerts", "noticeboard", "logos_web", "calendar", "advisor", "house", "mail")
BIG_TOOLS = 8


def _chars(value) -> int:
    return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")))


def _tool_group(name: str) -> str:
    if not name.startswith("mcp_"):
        return "built_in"
    return next((srv for srv in MCP_SERVERS if name.startswith(f"mcp_{srv}_")), "mcp_other")


def prompt_shape(body: bytes) -> dict:
    """What a chat request's prompt is made of, in characters: {"c": {persona, rules, memory, skills, other, tools, talk},
    "pics", "msgs", "tools_n", "groups": {group: chars}, "big": [[tool, chars], ...]}. Names and numbers only, never text.
    {} when the body is not a chat request."""
    try:
        req = json.loads(body)
        messages = req.get("messages")
        if not isinstance(messages, list):
            return {}
    except (ValueError, TypeError, AttributeError):
        return {}
    parts, rest = [], []
    for m in messages:
        if not rest and isinstance(m, dict) and m.get("role") in ("system", "developer"):
            content = m.get("content")
            if isinstance(content, list):
                content = " ".join(str(p.get("text") or "") for p in content if isinstance(p, dict))
            parts.append(str(content or ""))
        else:
            rest.append(m)
    text = "\n\n".join(parts)
    i = text.find(NAME_MARK)
    persona = text.rfind("\n", 0, i) + 1 if i >= 0 else 0
    cuts = []
    for label, header in PROMPT_MARKS:
        at = text.find(header, persona)
        if at < 0:
            continue
        if label == "memory":
            j = text.rfind(SEP, persona, at)
            if j >= 0 and at - (j + len(SEP)) <= 2:
                at = j
        cuts.append((at, label))
    cuts.sort()
    c = {"persona": persona, "rules": 0, "memory": 0, "skills": 0, "other": 0}
    edges = [(persona, "rules")] + cuts
    for n, (at, label) in enumerate(edges):
        end = edges[n + 1][0] if n + 1 < len(edges) else len(text)
        c[label] += max(0, end - at)
    tools = req.get("tools") if isinstance(req.get("tools"), list) else []
    groups, sizes = {}, []
    for t in tools:
        f = t.get("function") if isinstance(t, dict) and isinstance(t.get("function"), dict) else t
        name = f.get("name") if isinstance(f, dict) else None
        n = _chars(t)
        groups_key = _tool_group(name) if isinstance(name, str) else "built_in"
        groups[groups_key] = groups.get(groups_key, 0) + n
        if isinstance(name, str) and _TOOL_NAME.match(name):
            sizes.append([name, n])
    c["tools"] = _chars(tools) if tools else 0
    pics = 0
    talk = 0
    for m in rest:
        count, size = _pictures({"messages": [m]})
        pics += count
        talk += max(0, len(json.dumps(m, ensure_ascii=False)) - size)
    c["talk"] = talk
    sizes.sort(key=lambda t: (-t[1], t[0]))
    return {"c": c, "pics": pics, "msgs": len(rest), "tools_n": len(tools), "groups": groups, "big": sizes[:BIG_TOOLS]}


def called_in(data: bytes) -> str:
    """The last tool a piece of a reply calls, by name; "" when it calls none."""
    found = _CALLS.findall(data or b"")
    return found[-1].decode("ascii") if found else ""


def tools_view(tools: dict, now: float) -> dict:
    """``{agent: tool name}`` for ``/guard/health``: what each agent's turn in progress last called."""
    return {a: t["tool"] for a, t in list(tools.items()) if now - t["at"] <= TOOL_MEMORY}


# ── an agent's turn, counted (10 Dec, the chat's "Debug details") ──────────────────────────────────────
# A turn is a person's message and every model request the agent makes to answer it: the first brings the message,
# each later one a tool's result. The guard numbers them as they come, so the chat can say "request 3" while the agent
# works and "3 requests, 41 s" under the answer. Kept of the message: a hash, in memory only, so the same request sent
# again (hermes asks again after a cut or dropped reply) counts as one more of the same turn, not as a new turn.
def turn_mark(body: bytes) -> str:
    """What tells one new message from another: how many messages the request has and a hash of its last one.
    "" when it ends with tool results (a step of the turn in progress) or cannot be read."""
    try:
        msgs = json.loads(body).get("messages")
    except (ValueError, TypeError, AttributeError):
        return ""
    if not isinstance(msgs, list) or not msgs or not isinstance(msgs[-1], dict) or msgs[-1].get("role") == "tool":
        return ""
    last = json.dumps(msgs[-1], sort_keys=True, default=str).encode()
    return f"{len(msgs)}:{hashlib.sha256(last).hexdigest()[:16]}"


def turn_step(turns: dict, agent: str, mark: str, wall: float, now: float):
    """Count one request of ``agent``'s turn: ``(when the turn started, this request's number in it)``. A request
    with a ``mark`` other than the turn's starts a new turn at 1. None when it is a step of a turn the guard did
    not see start (it was restarted half-way): nothing is counted rather than counted wrong."""
    t = turns.get(agent)
    if mark and (t is None or t["mark"] != mark):
        t = turns[agent] = {"started": round(wall, 3), "n": 0, "mark": mark, "at": now}
    if t is None:
        return None
    t["n"] += 1
    t["at"] = now
    return t["started"], t["n"]


def recent_turn(turn, line: dict) -> dict:
    """What a finished request's row keeps for its turn's one-line summary: the turn, its number in it, the tools it
    brought the results of (names only) and whether its reply asked for another (``calls``: not the turn's last)."""
    if not turn:
        return {}
    out = {"turn": turn[0], **({"step": turn[1]} if turn[1] else {})}
    if line.get("tools_back"):
        out["tools_back"] = list(line["tools_back"])[:TOOLS_BACK_MAX]
    if line.get("calls"):
        out["calls"] = True
    return out


def turns_view(turns: dict, now: float) -> dict:
    """``{agent: {"started", "requests"}}`` for ``/guard/health``: each agent's turn in progress or last seen."""
    return {a: {"started": t["started"], "requests": t["n"]} for a, t in list(turns.items()) if now - t["at"] <= TOOL_MEMORY}


STOP_SAID = "Stopped."        # the whole reply of a request someone stopped (8 Dec): said, shown, and the turn ends
STOP_MEMORY = 120.0          # seconds the same request, sent again, gets that answer at once (hermes asks again)


class Cancelled(Exception):
    """A waiting request someone stopped (``Gate.cancel``)."""


class Gone(Exception):
    """A waiting request whose caller hung up (``Gate.enter``'s ``alive``)."""


class Held(Exception):
    """A house-speaker request while the model is held for the test: answered at once, never kept waiting."""


class Busy(Exception):
    """A household request whose caller parks it (``Gate.enter``'s ``parks``): the model is held for the test, or
    it has waited the line's bound. ``reason``: BUSY_TESTING or BUSY_LINE."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def hung_up(sock) -> bool:
    """Whether the caller of a request closed its connection. Its whole request has been read, so the socket has
    nothing more to say until it closes: readable with nothing to read is the end."""
    import select
    try:
        if not select.select([sock], [], [], 0)[0]:
            return False
        return sock.recv(1, socket.MSG_PEEK) == b""
    except (OSError, ValueError):
        return True


def stopped_body(model: str, stream: bool, said: str = STOP_SAID) -> bytes:
    """A whole, well-formed reply that says only "Stopped." (or ``said``): the caller's turn ends instead of asking
    again."""
    now = int(time.time())
    if not stream:
        return json.dumps({"id": "logos-stopped", "object": "chat.completion", "created": now, "model": model,
                           "choices": [{"index": 0, "finish_reason": "stop",
                                        "message": {"role": "assistant", "content": said}}],
                           "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}}).encode()
    return stopped_tail(model, True, role=True, said=said)


def stopped_tail(model: str, say: bool, role: bool = False, said: str = STOP_SAID) -> bytes:
    """The end of a streamed reply that was stopped: "Stopped." when it had no answer yet, then its proper close."""
    def piece(delta: dict, finish) -> bytes:
        return b"data: " + json.dumps({"id": "logos-stopped", "object": "chat.completion.chunk", "created": int(time.time()),
                                       "model": model, "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}).encode() + b"\n\n"
    first = {**({"role": "assistant"} if role else {}), **({"content": said} if say else {})}
    return (piece(first, None) if first else b"") + piece({}, "stop") + b"data: [DONE]\n\n"


class Gate:
    """At most ``slots`` requests at once, and only while their estimated tokens fit ``window()``.

    Waiting requests go in order of priority, then arrival; only the first in line may enter, so a
    large request is never passed over for ever. Every ``age_bump`` seconds waited moves a request one
    priority up, never above a person's message (the speaker stays first), so scheduled work is not
    starved by a busy chat. One request always runs alone, however large (the model server then
    refuses it, and hermes shortens the conversation). After ``max_wait`` the first in line goes in
    anyway, but only while ``room`` (the model server's own slots) has space: with one slot on the
    server it keeps its place, as the server would only queue it (and lose the order).

    While the model is held for the test (``held()``: the seconds the hold still has, 0 for none; :class:`Hold`) the
    test's requests go first and are not cut. A household request whose caller parks it (``parks``) is refused at
    once (:class:`Busy`); one whose caller cannot stays in the line, and the time it spent held does not count as
    waiting: when the hold ends the line goes as it would have, people's messages before scheduled work, each kind
    oldest first. A house-speaker request is not kept waiting (:class:`Held`). Outside a hold, a request that parks
    and has waited ``line_bound`` is refused too (0: never)."""

    def __init__(self, slots: int, window, max_wait: float = MAX_QUEUE_WAIT, clock=time.monotonic,
                 age_bump: float = AGE_BUMP, test_yield: float = TEST_YIELD, on_yield=None, held=None,
                 line_bound: float = LINE_BOUND):
        self.slots, self.window, self.max_wait, self.clock = max(1, int(slots)), window, max_wait, clock
        self.line_bound = line_bound
        self.room = self.slots            # the model server's own slots, when known (make_handler sets it)
        self.age_bump = age_bump
        # The model test gives way (see TEST): ``on_yield(tickets)`` cuts the running test requests named.
        self.test_yield, self.on_yield = test_yield, on_yield
        self.held = held                  # () -> seconds the hold on the model still has (0: none)
        self.spans = []                   # [began, ended or None]: when the model was held, by this gate's clock
        self.kinds = {}                   # ticket -> priority, of the running requests
        self.yielded = set()              # running test tickets already told to give way
        self.cond = threading.Condition()
        self.running = {}                 # ticket -> tokens
        self.waiting = []                 # (priority, seq, tokens, since, whose, kind)
        self.cancelled = set()            # seq of waiting requests someone stopped
        self.seq = itertools.count()
        self.stats = {"served": 0, "queued": 0, "waited_total": 0.0, "waited_max": 0.0, "forced": 0, "refused": 0}

    def _fits(self, tokens: int) -> bool:
        if not self.running:
            return True
        window = int(self.window() or 0)
        return len(self.running) < self.slots and (not window or sum(self.running.values()) + tokens <= window)

    def _held(self) -> float:
        """(lock held) The seconds the hold still has, 0 for none; and when it began and ended is noted."""
        try:
            left = float(self.held() or 0) if self.held is not None else 0.0
        except Exception:                     # never the request's trouble: no hold
            left = 0.0
        now = self.clock()
        if left > 0 and (not self.spans or self.spans[-1][1] is not None):
            self.spans.append([now, None])
            del self.spans[:-8]
        elif left <= 0 and self.spans and self.spans[-1][1] is None:
            self.spans[-1][1] = now
        return left

    def _free(self, since: float, now: float) -> float:
        """The seconds a request has waited since ``since``, without those the model was held."""
        held = sum(max(0.0, min(now, end if end is not None else now) - max(since, began)) for began, end in self.spans)
        return max(0.0, now - since - held)

    def _rank(self, w: tuple, now: float, held: bool = False) -> tuple:
        """Where a waiting request stands: its priority, raised one step per ``age_bump`` waited (never
        above a person's message), then its arrival. While the model is held, the test's go first."""
        prio = w[0]
        if held and prio >= TEST:
            return SPEAKER - 1, w[1]
        if PERSON < prio < TEST and self.age_bump > 0:     # the model test never moves up (see TEST)
            prio = max(PERSON, prio - int(self._free(w[3], now) // self.age_bump))
        return prio, w[1]

    def _give_way(self, prio: int, waited: float) -> float:
        """A household request waits behind test requests that have the model: once it has waited ``test_yield``
        (the house speaker: at once) they are cut. Returns the seconds until that is due, or None."""
        if prio >= TEST or self.on_yield is None or not self.running:
            return None
        mine = [t for t, p in self.kinds.items() if p >= TEST and t in self.running and t not in self.yielded]
        if not mine:
            return None
        left = (0.0 if prio == SPEAKER else self.test_yield) - waited
        if left > 0:
            return left
        try:
            self.yielded.update(self.on_yield(mine) or ())    # those it could cut; the others are asked again
        except Exception:                     # never the waiting request's trouble
            pass
        return None

    def _line(self) -> list:
        """The waiting requests in the order they will go."""
        now, held = self.clock(), self._held() > 0
        return sorted(self.waiting, key=lambda w: self._rank(w, now, held))

    def poke(self) -> None:
        """A hold began or ended: everyone waiting looks again."""
        with self.cond:
            self.cond.notify_all()

    def enter(self, tokens: int, prio: int = PERSON, max_wait: float = None, whose: str = "", kind: str = "",
              alive=None, alive_held=None, parks: bool = False) -> tuple:
        """Block until this request may run. Returns (ticket, seconds waited, forced).
        ``max_wait`` overrides the gate's own (a speaker question's is a few seconds). ``whose``: the agent's
        name, for the line the Models page shows. ``kind``: what the line calls it when that is not its
        priority's own word (a sub-agent's request, which waits as scheduled work does). ``alive``: asked every
        few seconds while it waits; False (its caller hung up) takes it out of the line (:class:`Gone`).
        ``alive_held``: the same, asked only while the model is held (a household request whose caller gave up
        during a hold of hours leaves the line, and does not take the model when the hold ends). ``parks``: its
        caller parks a refusal and does the work later, so it is refused (:class:`Busy`) rather than left to wait
        through a hold or beyond ``line_bound``."""
        limit = self.max_wait if max_wait is None else max_wait
        parks = parks and prio in (PERSON, SCHEDULED)      # the household's own; never the speaker's or the test's
        bound = self.line_bound if parks and self.line_bound and self.line_bound > 0 else 0.0
        with self.cond:
            me = (prio, next(self.seq), tokens, self.clock(), whose, kind)
            self.waiting.append(me)
            queued = False
            while True:
                if me[1] in self.cancelled:
                    self.cancelled.discard(me[1])
                    self.waiting.remove(me)
                    self.cond.notify_all()
                    raise Cancelled()
                now = self.clock()
                held = self._held()
                blocked = held > 0 and prio < TEST         # the model is the test's for now: the household waits
                if blocked and prio == SPEAKER:            # someone is standing there: told at once, not kept
                    self.waiting.remove(me)
                    self.cond.notify_all()
                    raise Held()
                if blocked and parks:                      # its agent parks it and asks again when the hold is over
                    self.waiting.remove(me)
                    self.stats["refused"] += 1
                    self.cond.notify_all()
                    raise Busy(BUSY_TESTING)
                waited, free = now - me[3], self._free(me[3], now)
                forced = free >= limit
                if not blocked and self._line()[0] is me and (
                        self._fits(tokens) or (forced and len(self.running) < self.slots)
                        or (forced and prio not in (SPEAKER, TEST) and len(self.running) < max(self.slots, self.room))):
                    break
                check = alive if alive is not None else alive_held if blocked else None
                if queued and check is not None and not check():
                    self.waiting.remove(me)
                    self.cond.notify_all()
                    raise Gone()
                if bound and not blocked and free >= bound:    # it would wait too long: parked by its caller instead
                    self.waiting.remove(me)
                    self.stats["refused"] += 1
                    self.cond.notify_all()
                    raise Busy(BUSY_LINE)
                queued = True
                wake = 5.0 if forced else limit - free
                if bound and not blocked:
                    wake = min(wake, bound - free)
                if PERSON < prio < TEST and self.age_bump > 0:
                    wake = min(wake, self.age_bump - free % self.age_bump)
                if held > 0:
                    wake = min(wake, held)               # the test is not cut for a household request meanwhile
                else:
                    due = self._give_way(prio, waited)
                    if due is not None:
                        wake = min(wake, due)
                self.cond.wait(timeout=max(0.05, min(5.0, wake)))
            self.waiting.remove(me)
            self.running[me[1]] = tokens
            self.kinds[me[1]] = prio
            self.stats["served"] += 1
            if queued:
                self.stats["queued"] += 1
            self.stats["waited_total"] += waited
            self.stats["waited_max"] = max(self.stats["waited_max"], waited)
            if forced and len(self.running) > 1:
                self.stats["forced"] += 1
            self.cond.notify_all()
            return me[1], waited, forced

    def cancel(self, seq: int) -> bool:
        """Take a waiting request out of the line (its ``enter`` raises :class:`Cancelled`). False: not waiting."""
        with self.cond:
            if not any(w[1] == seq for w in self.waiting):
                return False
            self.cancelled.add(seq)
            self.cond.notify_all()
            return True

    def cancel_kind(self, prio: int) -> int:
        """Take every waiting request of one kind out of the line (as :meth:`cancel`). How many."""
        with self.cond:
            seqs = [w[1] for w in self.waiting if w[0] == prio and w[1] not in self.cancelled]
            self.cancelled.update(seqs)
            self.cond.notify_all()
            return len(seqs)

    def leave(self, ticket) -> None:
        with self.cond:
            self.running.pop(ticket, None)
            self.kinds.pop(ticket, None)
            self.yielded.discard(ticket)
            self.cond.notify_all()

    def idle(self) -> bool:
        with self.cond:
            return not self.running and not self.waiting

    def longest_wait(self) -> float:
        """The seconds the household's longest-waiting request has waited (time held not counted); 0 for none."""
        with self.cond:
            self._held()
            now = self.clock()
            return max([self._free(w[3], now) for w in self.waiting if PERSON <= w[0] < TEST] or [0.0])

    def view(self) -> dict:
        with self.cond:
            s = dict(self.stats)
            served = s.pop("waited_total")
            now = self.clock()
            return {"slots": self.slots, "server_slots": self.room, "running": len(self.running),
                    "waiting": len(self.waiting), "held": self._held() > 0,
                    # in the order they will go: who (speaker, person, scheduled, sub) and how long so far
                    "line": [{"id": w[1], "who": w[5] or WHO.get(w[0], "person"), "seconds": round(now - w[3]), "agent": w[4],
                              "est_tokens": w[2]} for w in self._line()],
                    "tokens_running": sum(self.running.values()), "window": int(self.window() or 0),
                    # the model test's own share of the two counts above (the test waits for the household's to be 0)
                    "test_running": sum(1 for t in self.running if self.kinds.get(t, 0) >= TEST),
                    "test_waiting": sum(1 for w in self.waiting if w[0] >= TEST),
                    "served": s["served"], "queued": s["queued"], "forced": s["forced"], "refused": s["refused"],
                    "wait_avg_s": round(served / s["served"], 1) if s["served"] else 0.0,
                    "wait_max_s": round(s["waited_max"], 1)}


def doing_view(d: dict, now: float) -> dict:
    """One request that has the model, for ``/guard/health``: whose, what kind, how long, and what it is at:
    ``reading`` (the model reads the prompt: no word back yet), ``thinking`` or ``answering``."""
    watch = d.get("watch")
    phase = "reading" if not d.get("first") else "answering" if watch is not None and watch.answer else "thinking"
    return {"id": d.get("id"), "who": d["who"], "agent": d["agent"], "seconds": round(now - d["since"]), "est_tokens": d["est_tokens"],
            "waited_s": d["waited_s"], "phase": phase}


def usage(tail: bytes) -> dict:
    """prompt_tokens and completion_tokens from the end of a reply, when the server reported them."""
    out = {}
    for key in ("prompt_tokens", "completion_tokens"):
        i = tail.rfind(b'"%s":' % key.encode())
        if i >= 0:
            digits = tail[i + len(key) + 3:].lstrip()[:12]
            n = b"".join(itertools.takewhile(lambda c: c.isdigit(), (digits[j:j + 1] for j in range(len(digits)))))
            if n:
                out[key] = int(n)
    return out


# ── keeping the house speaker's instructions warm ───────────────────────────
# Measured 27 Nov on qwen3.6-35b-a3b (docs/speaker.md, "Keeping the prompt warm"): the Household
# agent's speaker requests start with ~24,000 tokens of tools and instructions. Read afresh that takes
# ~35 s; already held by LM Studio, 0.1 s, and ~1 s when only the end of the instructions changed (a new
# day's date, the hourly brain index). The model only reuses a prefix it computed itself, so the
# warm-up has to send exactly the same tools and system message as hermes does: the guard copies them.
WARM_MARK = "spoken aloud to the house speaker"  # in gateway.voice_converse.INSTRUCTIONS (a test checks)
THINK_MARK = "think it through before you answer"  # in gateway.voice_converse.THINK_RULE: this speaker turn may think
WARM_EVERY = 900.0      # seconds between warm-ups of one prompt (GUARD_WARM_EVERY; 0 turns them off)
WARM_IDLE = 60.0        # only once no chat request has started or ended for this long
WARM_HOLD = 90.0        # a speaker request waits at most this long for a warm-up of its own prompt
WARM_KEEP = 3           # prompts remembered: one for each agent the speaker talks to
WARM_TEXT = "."         # the warm-up's question; the real question differs from here on anyway


def warm_seed(body: bytes):
    """``(key, warm-up body)`` for a house-speaker chat request, else None.

    The warm-up is the same request cut after its leading system message, with :data:`WARM_TEXT` as the
    question, one token to answer and no streaming. The key names the agent's prompt by model and tools,
    so a newer prompt (the next day's) replaces the older one."""
    if WARM_MARK.encode() not in body:
        return None
    try:
        req = json.loads(body)
    except ValueError:
        return None
    msgs = req.get("messages") if isinstance(req, dict) else None
    if not isinstance(msgs, list):
        return None
    head = list(itertools.takewhile(lambda m: isinstance(m, dict) and m.get("role") in ("system", "developer"), msgs))
    if not any(WARM_MARK in str(m.get("content")) for m in head):
        return None                              # the words were in a message, not in the instructions
    seed = {k: v for k, v in req.items()
            if k not in ("messages", "stream", "stream_options", "max_tokens", "max_completion_tokens", "n")}
    seed.update(messages=head + [{"role": "user", "content": WARM_TEXT}], max_tokens=1, stream=False)
    key = hashlib.sha256(json.dumps([req.get("model"), req.get("tools")], sort_keys=True).encode()).hexdigest()[:12]
    return key, json.dumps(seed).encode()


class Warmer:
    """The speaker prompts to keep warm, and when each was last sent (by a real request or a warm-up)."""

    def __init__(self, every: float = WARM_EVERY, idle: float = WARM_IDLE, keep: int = WARM_KEEP,
                 clock=time.monotonic):
        self.every, self.idle, self.keep, self.clock = every, idle, keep, clock
        self.lock = threading.Lock()
        self.seeds: dict = {}            # key -> {"body", "auth", "path", "at"}
        self.busy: dict = {}             # key -> Event, set when its warm-up is over
        self.last = clock()              # when a chat request last started or ended
        self.stats = {"warmed": 0, "cold": 0, "last_s": None}

    def saw(self, body: bytes, auth: str = None, path: str = "/v1/chat/completions"):
        """Every chat request passes here. Returns the prompt's key for a speaker request."""
        seed = warm_seed(body)
        with self.lock:
            self.last = self.clock()
            if not seed:
                return None
            key, warm = seed
            self.seeds.pop(key, None)
            self.seeds[key] = {"body": warm, "auth": auth, "path": path, "at": self.clock()}
            while len(self.seeds) > self.keep:
                self.seeds.pop(next(iter(self.seeds)))
            return key

    def ended(self) -> None:
        with self.lock:
            self.last = self.clock()

    def hold(self, key: str, timeout: float = WARM_HOLD) -> float:
        """Wait for a warm-up of this prompt that is under way: reading it twice at once is slower
        for both. Returns the seconds waited."""
        with self.lock:
            ev = self.busy.get(key)
        if ev is None:
            return 0.0
        t = self.clock()
        ev.wait(timeout)
        return self.clock() - t

    def due(self) -> list:
        """``[(key, seed)]`` to warm now: quiet for ``idle``, and not sent for ``every``."""
        now = self.clock()
        with self.lock:
            if self.every <= 0 or now - self.last < self.idle:
                return []
            return [(k, dict(s)) for k, s in self.seeds.items() if now - s["at"] >= self.every and k not in self.busy]

    def begin(self, key: str) -> None:
        with self.lock:
            self.busy[key] = threading.Event()

    def end(self, key: str, seconds: float, ok: bool) -> None:
        with self.lock:
            ev = self.busy.pop(key, None)
            if key in self.seeds:
                self.seeds[key]["at"] = self.clock()
            self.last = self.clock()
            if ok:
                self.stats["warmed"] += 1
                self.stats["cold"] += seconds >= COLD_S
                self.stats["last_s"] = round(seconds, 1)
        if ev is not None:
            ev.set()

    def view(self) -> dict:
        with self.lock:
            return {"prompts": len(self.seeds), "every_s": self.every, **self.stats}


COLD_S = 5.0     # a warm-up this slow had to read the prompt afresh: LM Studio had let it go


def is_chat(command: str, path: str) -> bool:
    return command == "POST" and path.split("?", 1)[0].endswith("/chat/completions")


def is_full(first: bytes) -> bool:
    """True when the start of a reply is LM Studio's "the context is full" refusal."""
    return FULL.lower() in first.lower()


EFFORTS = ("minimal", "low", "medium", "high", "xhigh", "max")     # reasoning levels, least to most


def fix_reasoning(path: str, body: bytes, options_for, pc_level=lambda model: "default", acted: list = None) -> bytes:
    """Make a chat request's ``reasoning_effort`` one the model can take.

    hermes asks for a level ("medium"). A model whose reasoning is only on or off (LM Studio
    publishes ``["off", "on"]``) cannot take a level: LM Studio accepts the request, logs
    "reasoning 'medium' not supported" and falls back to its default. It refuses "on" and
    "off" in this field outright. So for such a model: "none" (off) passes, and any level is
    dropped, which leaves the model's default (on), exactly what happened before, without the
    warning. A model whose template takes only some levels (llama-server publishes them: Qwen4 takes
    low, high and xhigh, and answers 400 to "medium") gets the nearest one it takes, the higher of
    two equally near (6 Dec). Anything else passes untouched. ``options_for(model)`` returns the
    published options, or [] when unknown.

    The model PC's thinking level wins over the agent's ask (14 Dec): ``pc_level(model)`` is the model's
    ``thinking`` on the PC (``default``, ``off``, ``low``, ``high``, ``xhigh``; docs/model-pc.md). llama-server
    gives a request's ``reasoning_effort`` precedence over its own ``--chat-template-kwargs``, so hermes'
    "medium" (made "high" above) would undo a copy set to think low. For a model set to anything but
    ``default`` the request gets that level ("none" for ``off``), or none at all when the model's published
    levels leave it out (the server's own setting then stands). A request asking for "none" (or "off") keeps it.

    Since 15 Dec the level is made one the model takes only while its profile's ``reasoning_levels`` fix is on (the
    PC's level wins either way), and a model whose server publishes no levels yet takes the profile's
    ``thinking_levels``. ``acted``: that fix's id is appended when it changed the level."""
    if not path.split("?", 1)[0].endswith("/chat/completions") or b"reasoning_effort" not in body:
        return body
    try:
        req = json.loads(body)
    except ValueError:
        return body
    effort = req.get("reasoning_effort") if isinstance(req, dict) else None
    if not isinstance(effort, str) or effort == "none":
        return body
    model = str(req.get("model") or "")
    options = set(options_for(model) or []) or set(PROFILES.levels(model))
    pc = pc_level(model) or "default"
    if pc != "default" and effort != "off":
        want = "none" if pc == "off" else pc
        if want == effort:
            return body
        if want == "none" or not options or want in options:
            req["reasoning_effort"] = want
        else:
            del req["reasoning_effort"]
        return json.dumps(req).encode()
    fix = PROFILES.fix(model, "reasoning_levels")
    if not options or fix is None:
        return body
    if options <= {"off", "on"}:
        del req["reasoning_effort"]
        if acted is not None:
            acted.append(fix["id"])
        return json.dumps(req).encode()
    levels = [e for e in EFFORTS if e in options]
    if effort in options or effort not in EFFORTS or not levels:
        return body
    at = EFFORTS.index(effort)
    req["reasoning_effort"] = min(levels, key=lambda e: (abs(EFFORTS.index(e) - at), -EFFORTS.index(e)))
    if acted is not None:
        acted.append(fix["id"])
    return json.dumps(req).encode()


def thinking_in(cmd: str) -> str:
    """The thinking level a llama-server command line sets, as the PC watcher writes it (``--reasoning-budget 0``
    for off, ``--chat-template-kwargs {"reasoning_effort": …}`` for a level), else "default"."""
    if re.search(r"--reasoning-budget[\s=]+0(?!\d)", cmd):
        return "off"
    m = re.search(r'reasoning_effort\\*"\s*:\s*\\*"(\w+)', cmd)
    return m.group(1) if m else "default"


def quick_for_speaker(path: str, body: bytes) -> bytes:
    """A house-speaker request answers without thinking (``reasoning_effort: "none"``).

    Someone is standing at the speaker: 27 Nov the model thought for over three minutes about a
    misheard "This is the list." while the speaker gave up after 45 s. The voice instructions already
    ask for a short answer; this makes the model start it at once. Only the end of the request changes
    (how the answer begins), so the instructions LM Studio holds (:class:`Warmer`) still match.
    ``GUARD_SPEAKER_THINKING=1`` leaves speaker requests as hermes sent them.

    One turn may think (3 Dec): when the agent's "Think before answering at the speaker" setting is
    Always, or the person asked ("think about it", "take your time"), Logos adds :data:`THINK_MARK` to that
    turn's instructions (gateway/voice_converse.py THINK_RULE), and the request goes as hermes sent it."""
    if os.environ.get("GUARD_SPEAKER_THINKING") == "1" or not path.split("?", 1)[0].endswith("/chat/completions"):
        return body
    if WARM_MARK.encode() not in body:
        return body
    try:
        req = json.loads(body)
    except ValueError:
        return body
    msgs = req.get("messages") if isinstance(req, dict) else None
    if not isinstance(msgs, list):
        return body
    head = itertools.takewhile(lambda m: isinstance(m, dict) and m.get("role") in ("system", "developer"), msgs)
    head = [m for m in head]
    if not any(WARM_MARK in str(m.get("content")) for m in head):
        return body
    if any(THINK_MARK in str(m.get("content")) for m in head):
        return body                                  # this turn may think (see above)
    req["reasoning_effort"] = "none"
    return json.dumps(req).encode()


# ── a short prompt and the speaker's tools only (5 Dec) ─────────────────────────────────────
# gateway/voice_converse.py starts a speaker turn's instructions with SHORT_MARK when the words are about the
# house, the lists, timers, the weather or the calendar. hermes puts those instructions after the agent's own
# (soul, memory, skills: some 24,000 tokens with the tools); for such a turn the model gets only the system
# message from SHORT_MARK on, and only the tools below. A replay of real requests on 5 Dec: the right tool 11 times
# in 12, in about a second, against 5 in 12 with everything. hermes still runs any tool the model calls.
SHORT_MARK = "You are answering at the house speaker with a short set of tools"   # voice_converse.SHORT_MARK
#: The tools a short speaker turn keeps (hermes names an MCP server's tools ``mcp_<server>_<tool>``).
SPEAKER_TOOLS = frozenset({
    "set_timer", "list_timers", "cancel_timer", "undo_quick_command",                    # logos-fast-home
    "list_routines", "routine_options", "create_routine", "change_routine", "delete_routine",   # the same plugin (6 Dec)
    "recent_requests",                                # "why didn't that work?": what handled the last requests (6 Dec)
    "music",                                          # 10 Dec: the household's Spotify music (gateway/agent_music.py)
    "mcp_calendar_list_events", "mcp_calendar_list_calendars", "mcp_calendar_find_free_time",   # reading only
    "mcp_logos_web_weather",
})
SPEAKER_TOOL_PREFIXES = ("mcp_house_",)     # lights, scenes, switches and plugs, the robot vacuum, the other devices, the lists


def speaker_tool(tool) -> bool:
    """A tool definition (OpenAI shape) a short speaker turn keeps."""
    name = str(((tool or {}).get("function") or {}).get("name") or (tool or {}).get("name") or "") if isinstance(tool, dict) else ""
    # 9 Dec: hermes sends the model ``mcp__<server>__<tool>`` (its mcp_prefixed_tool_name); the names above have one
    # underscore, so a short turn lost the weather, the calendar and the house tools. Either form is the same tool.
    while "__" in name:
        name = name.replace("__", "_")
    return name in SPEAKER_TOOLS or name.startswith(SPEAKER_TOOL_PREFIXES)


def short_for_speaker(path: str, body: bytes) -> bytes:
    """A short speaker turn (see above): the system message from :data:`SHORT_MARK` on, and the speaker's tools
    only. Anything else passes untouched, and so does a request whose shape is not the expected one."""
    if not path.split("?", 1)[0].endswith("/chat/completions") or SHORT_MARK.encode() not in body:
        return body
    try:
        req = json.loads(body)
    except ValueError:
        return body
    msgs = req.get("messages") if isinstance(req, dict) else None
    if not isinstance(msgs, list):
        return body
    head = list(itertools.takewhile(lambda m: isinstance(m, dict) and m.get("role") in ("system", "developer"), msgs))
    marked = [m for m in head if isinstance(m.get("content"), str) and SHORT_MARK in m["content"]]
    if not marked:
        return body                                  # the words were in a message, not in the instructions
    marked[0]["content"] = marked[0]["content"][marked[0]["content"].index(SHORT_MARK):]
    req["messages"] = [m for m in head if m is marked[0]] + msgs[len(head):]   # the agent's own system parts go
    tools = [t for t in (req.get("tools") or []) if speaker_tool(t)]
    if tools:
        req["tools"] = tools
    else:
        req.pop("tools", None)
        req.pop("tool_choice", None)
    return json.dumps(req).encode()


# Qwen's advice against endless repetition in thinking mode. Without it the local model sometimes
# repeats itself in its reasoning until hermes cuts the stream ("runaway repetition loop"): four
# failed turns on 19-20 Nov, each after 5 to 11 minutes of silence.
PRESENCE_PENALTY = 1.5


# What a model's own card asks for, where it is not this guard's default (11 Dec: Qwen4 was tried with the 1.5
# presence penalty that Qwen3.6 needs against looping, and whatever temperature the server defaults to; its card
# asks for none of the first and its own figures for the rest, different with thinking off). Since 15 Dec this is the
# model profile's ``sampling`` (its ``does: sampling`` fix), then its ``presence_penalty`` fix (14 Dec: the Qwen4 copy
# "-pp" thinks with Qwen3.6's 1.5 too), else nothing. Each field is only ever added: a request that sets one keeps
# its own.
def sampling_for(model: str, thinking: bool = True, acted: list = None) -> dict:
    """The sampling fields to add for this model, from its profile (see above)."""
    out = {}
    f = PROFILES.fix(model, "sampling")
    if f:
        out.update(PROFILES.sampling(model, thinking))
        own = (f.get("settings") or {}).get("thinking" if thinking else "no_thinking")
        if isinstance(own, dict):        # the fix's own figures over the profile's (a reviewed proposal, 15 Dec)
            out.update({k: v for k, v in own.items() if isinstance(v, (int, float)) and not isinstance(v, bool)})
        if acted is not None and out:
            acted.append(f["id"])
    p = PROFILES.fix(model, "presence_penalty")
    if p:
        try:
            out["presence_penalty"] = float((p.get("settings") or {}).get("presence_penalty", PRESENCE_PENALTY))
        except (TypeError, ValueError):
            out["presence_penalty"] = PRESENCE_PENALTY
        if acted is not None:
            acted.append(p["id"])
    return out


def add_presence_penalty(path: str, body: bytes, acted: list = None) -> bytes:
    """Give a chat request the sampling its model wants (:func:`sampling_for`), each field unless the request sets
    its own: for most models that is :data:`PRESENCE_PENALTY` alone. Every kind of request (a chat, the house
    speaker, a scheduled job). 7 Dec: only the request's own field counts; before, the word anywhere in it (a page
    the agent had read that mentions it) left the request without one. ``acted``: the ids of the fixes that added a
    field are appended (the log line's ``fixes``)."""
    if not path.split("?", 1)[0].endswith("/chat/completions"):
        return body
    try:
        req = json.loads(body)
    except ValueError:
        return body
    if not isinstance(req, dict):
        return body
    which = []
    want = sampling_for(str(req.get("model") or ""), thinking=req.get("reasoning_effort") != "none", acted=which)
    add = {k: v for k, v in want.items() if k not in req}
    if not add:
        return body
    if acted is not None:
        acted.extend(x for x in which if x not in acted)
    req.update(add)
    return json.dumps(req).encode()


add_sampling = add_presence_penalty


# ── the loop watch (F33) ─────────────────────────────────────────────────────
# A local model can loop in its thinking: on 21 Nov qwen3.6 thought in circles for 715 s before
# hermes's own check cut it, and the person read "Your request was not processed". Text that goes round in
# circles compresses far better than real thinking (prod replies, 22 Nov: at most 5x over a 4,000
# character window; loops written to test this, 27x to 52x), so the guard scores the newest
# LOOP_WINDOW characters of the reply's THINKING every LOOP_EVERY characters. At LOOP_RATIO or more it
# drops the connection without the closing chunk: hermes then sees a dropped stream and asks again
# by itself, because no answer text has reached the person yet (thinking never counts as
# delivered). The answer itself is not watched: a long table can be repetitive and still right, and
# hermes's own check covers answers that loop. The request that
# looped is remembered for LOOP_MEMORY seconds; if it comes again it goes with a little more
# temperature, so the second try does not walk into the same circle.
LOOP_WINDOW = 12000          # characters, about 3,000 tokens
LOOP_EVERY = 2000
LOOP_RATIO = 8.0
LOOP_MEMORY = 600.0
LOOP_TEMPERATURE = 0.3       # added on a retry after a cut (from 0.6 when the request sets none), at most 1.0
# Tool-call arguments are watched too (13 Dec: a model wrote one line into a memory call's old_text for 243 s,
# 75,641 characters). Arguments are often structured and alike by nature, so the bar is much higher than
# for thinking: over the newest LOOP_WINDOW characters of one tool call's arguments, a file, an email or a
# doc scores 2 to 4, a markdown table 5, a JSON list of similar events 9 to 11, and even a list of objects
# identical but for their id 30 to 35; one line written again and again scores over 100. A cut needs
# TOOL_LOOP_RATIO, or the newest LOOP_WINDOW characters being one piece of text repeated word for word at
# least TOOL_LOOP_REPEATS times (a loop with a long period compresses less; real arguments never repeat
# 3,000 tokens verbatim).
TOOL_LOOP_RATIO = 50.0
TOOL_LOOP_REPEATS = 3


def compress_ratio(text: str) -> float:
    raw = text.encode("utf-8", "replace")
    return len(raw) / max(1, len(zlib.compress(raw, 6)))


def repeats_itself(text: str, times: int = TOOL_LOOP_REPEATS, probe: int = 64) -> bool:
    """True when the whole of text is one piece repeated word for word, at least `times` times."""
    if len(text) < probe * times:
        return False
    tail, end = text[-probe:], len(text) - probe
    for _ in range(8):                   # the nearest few earlier copies of the tail give the candidate periods
        at = text.rfind(tail, 0, end + probe - 1)
        if at < 0:
            return False
        period = len(text) - probe - at
        if period * times > len(text):
            return False
        if text[period:] == text[:-period]:
            return True
        end = at
    return False


class LoopWatch:
    """Reads a streamed chat reply (server-sent events) and says when its thinking, or a tool call's
    arguments, have become a loop."""

    def __init__(self, window: int = LOOP_WINDOW, every: int = LOOP_EVERY, ratio: float = LOOP_RATIO,
                 tool_ratio: float = TOOL_LOOP_RATIO):
        self.window, self.every, self.ratio, self.tool_ratio = window, every, ratio, tool_ratio
        self.pending, self.text, self.chars, self.next, self.worst = b"", "", 0, window, 0.0
        self.answer = 0                  # answer characters so far (counted, never scored)
        self.args = {}                   # tool call index -> [newest arguments text, characters, next check]
        self.tool_chars, self.tool_worst, self.why = 0, 0.0, ""

    def feed(self, chunk: bytes) -> bool:
        self.pending += chunk
        *lines, self.pending = self.pending.split(b"\n")
        for line in lines:
            line = line.strip()
            if not line.startswith(b"data:") or line[5:].strip() == b"[DONE]":
                continue
            try:
                event = json.loads(line[5:])
            except ValueError:
                continue
            for choice in (event.get("choices") or []) if isinstance(event, dict) else []:
                delta = (choice or {}).get("delta") or {}
                for key in ("reasoning_content", "reasoning"):     # thinking only (see above)
                    piece = delta.get(key)
                    if isinstance(piece, str) and piece:
                        self.text = (self.text + piece)[-self.window:]
                        self.chars += len(piece)
                if isinstance(delta.get("content"), str):
                    self.answer += len(delta["content"])
                for call in delta.get("tool_calls") or []:
                    piece = ((call or {}).get("function") or {}).get("arguments") if isinstance(call, dict) else None
                    if isinstance(piece, str) and piece:
                        a = self.args.setdefault(call.get("index", 0), ["", 0, self.window])
                        a[0] = (a[0] + piece)[-self.window:]
                        a[1] += len(piece)
                        self.tool_chars += len(piece)
        if self.tool_ratio > 0:
            for a in self.args.values():
                if a[1] < a[2]:
                    continue
                a[2] = a[1] + self.every
                score = compress_ratio(a[0])
                self.tool_worst = max(self.tool_worst, score)
                if score >= self.tool_ratio or repeats_itself(a[0]):
                    self.why = "tool"
                    return True
        if self.chars < self.next:
            return False
        self.next = self.chars + self.every
        score = compress_ratio(self.text)
        self.worst = max(self.worst, score)
        if score >= self.ratio:
            self.why = "thinking"
            return True
        return False


def body_key(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


def warm_after_loop(body: bytes, by: float = LOOP_TEMPERATURE) -> bytes:
    """The same request again after a loop cut: a little more temperature (the loop watch's ``warmer_by``)."""
    try:
        req = json.loads(body)
    except ValueError:
        return body
    if not isinstance(req, dict):
        return body
    try:
        base = float(req.get("temperature")) if req.get("temperature") is not None else 0.6
    except (TypeError, ValueError):
        base = 0.6
    req["temperature"] = round(min(1.0, base + by), 2)
    return json.dumps(req).encode()


def loop_watch_for(model, ratio: float = LOOP_RATIO, window: int = LOOP_WINDOW, every: int = LOOP_EVERY):
    """A LoopWatch for this model's reply, with its profile's settings over the guard's (None: the fix is off)."""
    f = PROFILES.fix(model, "loop_watch")
    if f is None or ratio <= 0:
        return None
    st = f.get("settings") or {}
    try:
        w = LoopWatch(int(st.get("window", window)), int(st.get("every", every)), float(st.get("ratio", ratio)),
                      float(st.get("tool_ratio", TOOL_LOOP_RATIO)))
    except (TypeError, ValueError):
        w = LoopWatch(window, every, ratio)
    w.fix_id = f["id"]
    return w


def warmer_by(model) -> float:
    f = PROFILES.fix(model, "loop_watch")
    try:
        return float(((f or {}).get("settings") or {}).get("warmer_by", LOOP_TEMPERATURE))
    except (TypeError, ValueError):
        return LOOP_TEMPERATURE


# ── tool calls written as text (15 Dec) ─────────────────────────────────────────────────────
# Qwen models sometimes write a tool call into the answer instead of making it: the testing ground's group chat checks
# on 13-15 Dec answered "<tool_call>\n<function=execute_code>\n<parameter=code>\n…" (Qwen3-Coder's XML form, which
# llama-server's parser missed), and the model's JSON form ("<tool_call>{"name": …, "arguments": …}</tool_call>") or bare
# JSON are the same mistake. hermes then shows the person the raw text and runs nothing. When the model's profile has
# ``heal_tool_calls`` on, the guard turns such text into proper OpenAI ``tool_calls``, streamed or not: only a tool the
# request offered, only arguments that parse (an object; an XML parameter typed by the tool's schema), and only when
# nothing but the calls follows the first mark (text before it stays the answer's text). Anything else is left as it was.
# A streamed reply's content is held back from the first sign of a mark until it is clear (the end of the reply for a
# whole mark); the thinking before it is not. Each repair is counted in the log line (``healed``).
HEAL_MARKS = ("<tool_call>", "<function=")
_HEAL_BLOCK = re.compile(r"<tool_call>(.*?)(?:</tool_call>|\Z)", re.S)
_HEAL_FUNC = re.compile(r"<function=([^>\n]{1,80})>(.*?)(?:</function>|\Z)", re.S)
_HEAL_PARAM = re.compile(r"<parameter=([^>\n]{1,80})>(.*?)(?:</parameter>|(?=<parameter=)|\Z)", re.S)


def heal_tools(body: bytes) -> dict:
    """The tools a chat request offers: name -> the properties of its parameters (for typing XML values)."""
    try:
        tools = json.loads(body).get("tools")
    except (ValueError, TypeError, AttributeError):
        return {}
    out = {}
    for t in tools if isinstance(tools, list) else ():
        f = t.get("function") if isinstance(t, dict) and isinstance(t.get("function"), dict) else t
        if isinstance(f, dict) and isinstance(f.get("name"), str) and f["name"]:
            params = f.get("parameters") if isinstance(f.get("parameters"), dict) else {}
            props = params.get("properties") if isinstance(params.get("properties"), dict) else {}
            out[f["name"]] = props
    return out


def _json_call(obj, tools: dict):
    """(name, arguments) from {"name", "arguments" | "parameters"} (or OpenAI's {"function": {…}}), or None."""
    if isinstance(obj, dict) and isinstance(obj.get("function"), dict) and "name" not in obj:
        obj = obj["function"]
    if not isinstance(obj, dict) or not isinstance(obj.get("name"), str) or obj["name"] not in tools:
        return None
    args = obj.get("arguments", obj.get("parameters", {}))
    if isinstance(args, str):
        try:
            args = json.loads(args) if args.strip() else {}
        except ValueError:
            return None
    return (obj["name"], args) if isinstance(args, dict) else None


def _xml_value(raw: str, schema):
    """A parameter's value as written between its tags, typed by the tool's schema; a ValueError when it does not
    parse as that type."""
    value = raw[1:] if raw.startswith("\n") else raw
    value = value[:-1] if value.endswith("\n") else value
    kind = schema.get("type") if isinstance(schema, dict) else None
    kinds = set(kind) if isinstance(kind, list) else {kind}
    if not kind or "string" in kinds:
        return value
    got = json.loads(value.strip())
    ok = {"integer": lambda v: isinstance(v, int) and not isinstance(v, bool), "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
          "boolean": lambda v: isinstance(v, bool), "object": lambda v: isinstance(v, dict), "array": lambda v: isinstance(v, list),
          "null": lambda v: v is None}
    if not any(ok.get(k, lambda v: True)(got) for k in kinds):
        raise ValueError(f"not {kind}")
    return got


def _xml_calls(text: str, tools: dict):
    """[(name, arguments)] from one or more <function=…> elements (nothing else but blanks between), or None."""
    calls, pos = [], 0
    for m in _HEAL_FUNC.finditer(text):
        if text[pos:m.start()].strip():
            return None
        name = m.group(1).strip()
        if name not in tools:
            return None
        args, at, inner = {}, 0, m.group(2)
        for pm in _HEAL_PARAM.finditer(inner):
            if inner[at:pm.start()].strip():
                return None
            key = pm.group(1).strip()
            try:
                args[key] = _xml_value(pm.group(2), (tools.get(name) or {}).get(key))
            except ValueError:
                return None
            at = pm.end()
        if inner[at:].strip():
            return None
        calls.append((name, args))
        pos = m.end()
    return calls if calls and not text[pos:].strip() else None


def _block_calls(block: str, tools: dict):
    block = block.strip()
    if block.startswith("<function="):
        return _xml_calls(block, tools)
    if block.startswith("{"):
        try:
            c = _json_call(json.loads(block), tools)
        except ValueError:
            return None
        return [c] if c else None
    return None


def parse_tool_text(text, tools: dict):
    """``(the text before the calls, [(name, arguments)])`` when an answer's text is tool calls written out (see
    above), else None."""
    if not tools or not isinstance(text, str) or not text.strip():
        return None
    starts = [i for i in (text.find(m) for m in HEAL_MARKS) if i >= 0]
    if starts:
        at = min(starts)
        prefix, rest = text[:at], text[at:]
        if rest.startswith("<function="):
            calls = _xml_calls(rest, tools)
            return (prefix, calls) if calls else None
        calls, pos = [], 0
        for m in _HEAL_BLOCK.finditer(rest):
            if rest[pos:m.start()].strip():
                return None
            got = _block_calls(m.group(1), tools)
            if not got:
                return None
            calls.extend(got)
            pos = m.end()
        return (prefix, calls) if calls and not rest[pos:].strip() else None
    s = text.strip()
    if s.startswith("```"):
        s = re.sub(r"\A```[A-Za-z]*\s*|\s*```\Z", "", s)
    if s[:1] not in ("{", "["):
        return None
    try:
        obj = json.loads(s)
    except ValueError:
        return None
    items = obj if isinstance(obj, list) else [obj]
    calls = [_json_call(o, tools) for o in items]
    return ("", calls) if calls and all(calls) else None


def _call_id() -> str:
    return "call_" + os.urandom(9).hex()


def _tool_call(i: int, name: str, args: dict) -> dict:
    return {"index": i, "id": _call_id(), "type": "function",
            "function": {"name": name, "arguments": json.dumps(args, ensure_ascii=False)}}


def heal_whole(data: bytes, tools: dict) -> tuple:
    """A whole (not streamed) chat reply: ``(the reply, calls healed)``, its first choice's text turned into
    ``tool_calls`` when it is calls written out."""
    try:
        reply = json.loads(data)
        choice = reply["choices"][0]
        msg = choice["message"]
    except (ValueError, KeyError, IndexError, TypeError):
        return data, 0
    if not isinstance(msg, dict) or msg.get("tool_calls"):
        return data, 0
    got = parse_tool_text(msg.get("content"), tools)
    if not got:
        return data, 0
    prefix, calls = got
    msg["content"] = prefix.strip() or None
    msg["tool_calls"] = [{k: v for k, v in _tool_call(i, n, a).items() if k != "index"} for i, (n, a) in enumerate(calls)]
    choice["finish_reason"] = "tool_calls"
    return json.dumps(reply).encode(), len(calls)


class Healer:
    """Reads a streamed chat reply (server-sent events) and passes it on, holding back its text from the first sign of
    a tool call written out; at the end of the reply that text becomes ``tool_calls`` when it is calls (see above),
    else it goes on as it came. ``feed(chunk)`` returns what to send now, ``close()`` what is left at the end."""

    def __init__(self, tools: dict):
        self.tools, self.pending, self.sent, self.text = tools, b"", "", ""
        self.held, self.state, self.healed, self.last = [], "watch", 0, None

    def _may(self, text: str) -> bool:
        if any(m in text for m in HEAL_MARKS):
            return True
        if any(text.endswith(m[:k]) for m in HEAL_MARKS for k in range(1, len(m))):
            return True
        t = text.lstrip()                                 # bare JSON: an object, or a list of objects
        return not self.sent.strip() and (t[:1] == "{" or (t[:1] == "[" and t[1:].lstrip()[:1] in ("", "{")))

    def feed(self, chunk: bytes) -> bytes:
        if self.state == "done":
            out, self.pending = self.pending + chunk, b""
            return out
        self.pending += chunk
        *lines, self.pending = self.pending.split(b"\n")
        return b"".join(self._line(line) for line in lines)

    def close(self) -> bytes:
        tail, self.pending = self.pending, b""
        if self.state != "hold":
            return tail
        if tail:
            self.held.append((tail, None))
        return self._resolve()

    def _release(self) -> bytes:
        out = b"".join(raw for raw, _ in self.held)
        self.sent, self.text, self.held, self.state = self.sent + self.text, "", [], "watch"
        return out

    def _line(self, line: bytes) -> bytes:
        raw = line + b"\n"
        if self.state == "done":
            return raw
        s, ev = line.strip(), None
        if s.startswith(b"data:"):
            if s[5:].strip() == b"[DONE]":
                return (self._resolve() if self.state == "hold" else b"") + raw
            try:
                ev = json.loads(s[5:])
            except ValueError:
                ev = None
        if not isinstance(ev, dict):
            if self.state == "hold":
                self.held.append((raw, None))
                return b""
            return raw
        self.last = ev
        choices = ev.get("choices") if isinstance(ev.get("choices"), list) else []
        choice = choices[0] if choices and isinstance(choices[0], dict) else {}
        delta = choice.get("delta") if isinstance(choice.get("delta"), dict) else {}
        piece = delta.get("content") if isinstance(delta.get("content"), str) else ""
        if delta.get("tool_calls"):                       # real tool calls: nothing to heal
            out = self._release() + raw
            self.state = "done"
            return out
        if self.state == "watch":
            if piece and self._may(self.sent + piece):
                self.state, self.text = "hold", piece
                self.held.append((raw, ev))
                if choice.get("finish_reason"):
                    return self._resolve()
                return b""
            self.sent += piece
            if choice.get("finish_reason"):
                self.state = "done"
            return raw
        self.held.append((raw, ev))
        self.text += piece
        if choice.get("finish_reason"):
            return self._resolve()
        if not self._may(self.sent + self.text):
            return self._release()
        return b""

    def _resolve(self) -> bytes:
        got = parse_tool_text(self.sent + self.text, self.tools)
        prefix, calls = got if got else ("", [])
        if not calls or not (prefix.startswith(self.sent) or not self.sent.strip()):
            out = self._release()
            self.state = "done"
            return out
        extra = prefix[len(self.sent):] if prefix.startswith(self.sent) else ""
        base = {k: self.last[k] for k in ("id", "object", "created", "model", "system_fingerprint") if k in (self.last or {})}
        ev = lambda delta, finish=None: b"data: " + json.dumps({**base, "choices": [
            {"index": 0, "delta": delta, "finish_reason": finish}]}).encode() + b"\n\n"
        out, finish = [], None
        for raw, e in self.held:
            if e is None:
                continue
            choices = e.get("choices") if isinstance(e.get("choices"), list) else []
            choice = choices[0] if choices and isinstance(choices[0], dict) else {}
            if choice.get("finish_reason"):
                finish = e
                continue
            delta = {k: v for k, v in (choice.get("delta") or {}).items() if k not in ("content", "role") and v not in (None, "")}
            if delta:                                     # thinking that came in among the text
                out.append(ev(delta))
        if extra.strip():
            out.append(ev({"content": extra}))
        for i, (name, args) in enumerate(calls):
            out.append(ev({"tool_calls": [_tool_call(i, name, args)]}))
        if finish is not None:
            finish = json.loads(json.dumps(finish))
            finish["choices"][0]["finish_reason"] = "tool_calls"
            finish["choices"][0]["delta"] = {}
            out.append(b"data: " + json.dumps(finish).encode() + b"\n\n")
        else:
            out.append(ev({}, "tool_calls"))
        self.held, self.text, self.state, self.healed = [], "", "done", len(calls)
        return b"".join(out)


def off_body() -> bytes:
    return json.dumps({"error": {"message": OFF_MESSAGE, "type": "model_server_off",
                                 "code": "model_server_off"}}).encode()


def make_handler(upstream: str, connect_timeout: float = 3.0, read_timeout: float = 900.0,
                 wait: float = WAIT, retry_every: float = RETRY_EVERY, sleep=time.sleep,
                 known_off: float = KNOWN_OFF, slots: int = SLOTS, max_queue_wait: float = MAX_QUEUE_WAIT,
                 log=print, loop_ratio: float = LOOP_RATIO, loop_window: int = LOOP_WINDOW, loop_every: int = LOOP_EVERY,
                 windows: dict = None, warm_every: float = WARM_EVERY, warm_idle: float = WARM_IDLE,
                 speaker_wait: float = SPEAKER_MAX_WAIT, age_bump: float = AGE_BUMP, state_dir: str = "",
                 test_agents=(), test_yield: float = TEST_YIELD, drop_gone: str = "test",
                 hold_watchdog: float = HOLD_WATCHDOG, hold_max: float = HOLD_MAX, wall=time.time,
                 line_bound: float = LINE_BOUND, line_free: float = LINE_FREE, test_model_keep: float = TEST_MODEL_KEEP,
                 pc_thinking: dict = None):
    """``test_agents``: the names (as their instructions give them) of the agents the model test uses: their
    requests are :data:`TEST`. ``drop_gone``: whose requests are dropped when their caller hangs up while they wait
    or while the model reads the prompt: "test" (the model test's only), "all", or "off". ``pc_thinking``: the
    model PC's thinking level of each model not set to ``default`` (:func:`fix_reasoning`; the running model's own
    command line, when llama-swap shows it, says it afresh)."""
    import select
    test_names = {" ".join(str(n).split()).lower() for n in test_agents or () if str(n).strip()}
    target = urllib.parse.urlsplit(upstream)
    host, port = target.hostname, target.port or 80
    loader = Loader(host, port, windows or {}, log=log)
    # For /guard/health: whether the last attempt found the model server off, and since when.
    # ``known_off_at``: when a request last waited the whole minute in vain. hermes tries a failed
    # call several times (and probes it once more without streaming); without this each of those
    # would wait a minute too, and the person would hear nothing for five.
    state = {"off": False, "off_since": None, "known_off_at": -known_off}
    looped: dict = {}                       # body key -> when its reply was cut for looping
    # Replies streaming now, for the dashboard's "still thinking" line (F33): how long, how much
    # thinking and answer so far, and the loop score. Numbers only, never text.
    live: dict = {}
    live_ids = itertools.count(1)
    # What holds the model now and what held it lately (8 Dec, the Models page's queue): each request that has the
    # model from the moment it gets it (reading the prompt is most of a cold turn, and nothing streams then), and
    # the last RECENT finished ones. Whose (the agent's name), what kind, how long and how big: never text.
    doing: dict = {}
    tools: dict = {}     # agent -> {"tool", "at"}: the tool its turn in progress last called (see tool_of)
    turns: dict = {}     # agent -> {"started", "n", "mark", "at"}: its turn's requests, counted (see turn_step)
    recent: list = load_recent(state_dir)
    stopped: dict = {}                      # body key -> when someone stopped it (STOP_MEMORY)
    options = {"at": -OPTIONS_TTL, "by_model": {}, "window": 0, "parallel": 0, "pc": {}}
    pc_set = {str(k): str(v) for k, v in (pc_thinking or {}).items()}

    def give_way(tickets) -> None:
        """Cut the running test requests named (Gate._give_way): the model server stops when its connection closes,
        and the test's caller sees a dropped reply and asks again, behind the household's request."""
        cut = []
        for t in tickets:
            d = doing.get(t)
            if d is None:                    # it has the model but has not started yet: asked again in a moment
                continue
            cut.append(t)
            d["yield"] = True
            try:
                if d.get("sock") is not None:
                    d["sock"].shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        if cut:
            print(f"model test: {len(cut)} request(s) cut for a household request", flush=True)
        return cut

    # The model held for the test on its own (see HOLD_PATH): the household's requests wait, the speaker is told.
    hold = Hold(state_dir, wall=wall, max_s=hold_max, watchdog=hold_watchdog, log=log)
    gate = Gate(slots, lambda: options["window"], max_wait=max_queue_wait, age_bump=age_bump,
                test_yield=test_yield, on_yield=give_way, held=hold.left, line_bound=line_bound)
    hold.changed = gate.poke
    told = TestModel(keep=test_model_keep)       # a test that gives way: the candidate it is running now
    test_fixes = TestFixes(keep=test_model_keep) # the test's with-and-without proof of one fix (15 Dec)

    def tests_model() -> str:
        """The model whose unnamed requests are the test's now (see TEST_MODEL_PATH): the hold's while the model is
        held, else what a test that gives way said. "" for none."""
        return hold.model() or told.get()

    def busy_now():
        """Why the household's parked work should not be sent again yet, for ``/guard/health`` (``busy``): the
        model held for the test, or the line long; None when the model is free for it."""
        h = hold.view()
        if h:
            return {"reason": BUSY_TESTING, "until": h["until"], "says": h["says"]}
        longest = gate.longest_wait()
        if line_free > 0 and longest >= line_free:
            return {"reason": BUSY_LINE, "until": None, "says": "", "waited_s": round(longest)}
        return None

    class CallerGone(OSError):
        """The caller hung up while the model was still reading its prompt."""
    warmer = Warmer(warm_every, warm_idle)

    def swap_options() -> None:
        """llama-swap: the window and slots of the running model (its list; llama-server's ``/props``
        ``total_slots``, else ``--parallel`` in its command line)."""
        def get(path):
            conn = http.client.HTTPConnection(host, port, timeout=connect_timeout)
            try:
                conn.request("GET", path)
                r = conn.getresponse()
                data = r.read()
                if r.status >= 400:
                    raise OSError(f"{path}: {r.status}")
                return json.loads(data or b"{}")
            finally:
                conn.close()
        running = [r for r in (get("/running").get("running") or []) if r.get("state") == "ready"]
        listed = {str(m.get("id")): m for m in get("/v1/models").get("data", []) if isinstance(m, dict)}
        windows, par, efforts = [], [], {}
        for r in running:
            windows.append(int((listed.get(str(r.get("model"))) or {}).get("context_length") or 0))
            m = re.search(r"(?:^|\s)(?:-np|--parallel)[\s=]+(\d+)", str(r.get("cmd") or ""))
            try:            # the server's own count first: /running's command line may be stale (4 Dec)
                props = get(f"/upstream/{r.get('model')}/props")
                total = int(props.get("total_slots") or 0)
                caps = props.get("chat_template_caps") or {}        # the reasoning levels its template takes
                efforts[str(r.get("model"))] = [str(e) for e in caps.get("reasoning_effort_levels") or []]
            except (OSError, ValueError, AttributeError, TypeError, http.client.HTTPException):
                total = 0
            par.append(total or (int(m.group(1)) if m else 1))
            options["pc"][str(r.get("model"))] = thinking_in(str(r.get("cmd") or ""))
        options["by_model"] = efforts
        options["window"] = max(windows or [0])
        options["parallel"] = max(par or [0])

    def fit_slots() -> None:
        """One reply at a time (``slots``), never more than the server's own slots; ``room``: those."""
        gate.slots = max(1, min(slots, options["parallel"] or slots))
        gate.room = max(gate.slots, int(options["parallel"] or 0))

    def options_for(model: str) -> list:
        """LM Studio's published reasoning options for ``model``, refreshed every ten minutes; within seconds for
        a model they do not know yet: on 14 Dec a Qwen4 copy just swapped in got hermes' "medium" unchanged, and 400."""
        def known_as(m):
            known = options["by_model"]
            return m if m in known else next((k for k in known if m.endswith("/" + k)), None)
        age = time.monotonic() - options["at"]
        if age > OPTIONS_TTL or (model and age > OPTIONS_UNKNOWN_TTL and known_as(model) is None):
            options["at"] = time.monotonic()
            try:
                conn = http.client.HTTPConnection(host, port, timeout=connect_timeout)
                conn.request("GET", "/api/v1/models")
                data = json.loads(conn.getresponse().read() or b"{}")
                conn.close()
                models = [m for m in data.get("models", data.get("data", [])) if isinstance(m, dict)]
                options["by_model"] = {
                    str(m.get("key") or m.get("id")): list(((m.get("capabilities") or {}).get("reasoning") or {})
                                                           .get("allowed_options") or [])
                    for m in models}
                # The loaded window and LM Studio's own parallel slots, for the queue.
                configs = [i.get("config") or {} for m in models for i in (m.get("loaded_instances") or [])]
                options["window"] = max([int(c.get("context_length") or 0) for c in configs] or [0])
                options["parallel"] = max([int(c.get("parallel") or 0) for c in configs] or [0])
                if not models:
                    swap_options()
                fit_slots()
            except (OSError, ValueError, http.client.HTTPException):
                try:
                    swap_options()
                    fit_slots()
                except (OSError, ValueError, http.client.HTTPException):
                    pass                            # unknown: requests pass unchanged
        known = options["by_model"]
        if model not in known:                          # the model gateway may put its provider's name first
            model = next((k for k in known if model.endswith("/" + k)), model)
        return known.get(model, [])

    def pc_level(model: str) -> str:
        """The model PC's thinking level for ``model``: its running command line's, else the PC's settings."""
        for known in (options["pc"], pc_set):
            name = model if model in known else next((k for k in known if model.endswith("/" + k)), None)
            if name is not None:
                return known[name]
        return "default"

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "logos-model-guard"

        def log_message(self, *args) -> None:
            pass

        def _body(self) -> bytes:
            if "chunked" in (self.headers.get("Transfer-Encoding") or "").lower():
                out = b""
                while True:
                    size = int(self.rfile.readline().split(b";", 1)[0].strip() or b"0", 16)
                    if size == 0:
                        self.rfile.readline()
                        return out
                    out += self.rfile.read(size)
                    self.rfile.readline()
            length = int(self.headers.get("Content-Length") or 0)
            return self.rfile.read(length) if length else b""

        def _off(self) -> None:
            body = off_body()
            self.send_response(503)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            self.end_headers()
            self._write(body)
            self.close_connection = True

        def _busy(self, reason: str) -> None:
            """The 503 ``model_busy`` (see BUSY_CODE): the caller parks the work and does it when the model is free."""
            h = hold.view() if reason == BUSY_TESTING else None
            body = busy_body(reason, (h or {}).get("until"), (h or {}).get("says") or "")
            self.send_response(503)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            self.end_headers()
            self._write(body)
            self.close_connection = True

        def _cancel(self) -> None:
            """POST /guard/cancel {"id": n} (8 Dec): stop the request with that id, running or waiting. The model
            server stops writing when its connection closes; the caller gets "Stopped." as the whole reply."""
            try:
                wanted = int((json.loads(self._body() or b"{}") or {}).get("id"))
            except (ValueError, TypeError, AttributeError):
                wanted = -1
            d = doing.get(wanted)
            if d is not None:
                d["stop"] = True
                try:
                    if d.get("sock") is not None:
                        d["sock"].shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                done = "running"
            else:
                done = "waiting" if gate.cancel(wanted) else ""
            if done:
                print(f"request {wanted} stopped by hand ({done})", flush=True)
            out = json.dumps({"stopped": bool(done), "was": done}).encode()
            self.send_response(200 if done else 404)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(out)))
            self.send_header("Connection", "close")
            self.end_headers()
            self._write(out)

        def _drop(self) -> None:
            """POST /guard/drop {"who": "test"} (11 Dec): every request of the model test, running or waiting, is
            stopped, as /guard/cancel stops one. For the end of a test night: nothing of it is left in the line.
            Only the test's: the household's requests cannot be cleared this way."""
            try:
                who = (json.loads(self._body() or b"{}") or {}).get("who")
            except (ValueError, AttributeError):
                who = None
            waiting = running = 0
            if who == "test":
                waiting = gate.cancel_kind(TEST)
                for d in list(doing.values()):
                    if d.get("who") != "test" or d.get("stop"):
                        continue
                    d["stop"] = True
                    running += 1
                    try:
                        if d.get("sock") is not None:
                            d["sock"].shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass
                if waiting or running:
                    print(f"model test dropped: {running} running, {waiting} waiting", flush=True)
            out = json.dumps({"ok": who == "test", "stopped": running, "dropped": waiting}).encode()
            self.send_response(200 if who == "test" else 400)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(out)))
            self.send_header("Connection", "close")
            self.end_headers()
            self._write(out)

        def _json(self, status: int, data: dict) -> None:
            out = json.dumps(data).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(out)))
            self.send_header("Connection", "close")
            self.end_headers()
            self._write(out)

        def _hold(self) -> None:
            """POST /guard/hold {"until": epoch, "by": "test", "says": "14:00", "model": id} (11 Dec): the model is
            the test's until then; said again every minute by whoever holds it (see HOLD_WATCHDOG). ``model``: the
            one the test is running now, whose unnamed requests are the test's (see TEST_MODEL_PATH). ``{"release":
            true}``, or DELETE, ends it. The answer says what holds now: ``{"ok", "hold": {...} or null}``."""
            try:
                req = json.loads(self._body() or b"{}") or {}
            except (ValueError, AttributeError):
                req = None
            if self.command == "DELETE" or (isinstance(req, dict) and req.get("release")):
                return self._json(200, {"ok": True, "released": hold.release(), "hold": None})
            model = req.get("model") if isinstance(req, dict) else None      # absent: as it was
            got = (hold.set(req.get("until"), req.get("by") or "test", req.get("says") or "",
                            model if isinstance(model, str) else None) if isinstance(req, dict) else None)
            if got is None:
                return self._json(400, {"ok": False, "error": "until must be a time still to come (epoch seconds)", "hold": hold.view()})
            return self._json(200, {"ok": True, "hold": got})

        def _test_model(self) -> None:
            """POST /guard/test-model {"model": id}: a test that gives way says which candidate it is running now
            (``""`` or null: none, or the household's own model). Forgotten two minutes after it was last said."""
            try:
                req = json.loads(self._body() or b"{}") or {}
            except (ValueError, AttributeError):
                req = None
            model = req.get("model") if isinstance(req, dict) else 0
            if not (model is None or isinstance(model, str)):
                return self._json(400, {"ok": False, "error": "model must be a model id, or empty for none"})
            return self._json(200, {"ok": True, "model": told.set(model) or None})

        def _test_fixes(self) -> None:
            """POST /guard/test-fixes {"model": id, "fixes": [...]}: the version of some fixes the test's own requests
            for that model get, for a with-and-without proof (see TEST_FIXES_PATH). No fixes: none."""
            try:
                req = json.loads(self._body() or b"{}") or {}
                if not isinstance(req, dict) or not (req.get("model") is None or isinstance(req.get("model"), str)):
                    raise ValueError("model must be a model id")
                got = test_fixes.set(req.get("model") or "", req.get("fixes"))
            except (ValueError, AttributeError) as e:
                return self._json(400, {"ok": False, "error": str(e)[:200]})
            log(json.dumps({"event": "test_fixes", "at": time.strftime("%Y-%m-%d %H:%M:%S"), **got}), flush=True)
            return self._json(200, {"ok": True, **got})

        def _stopped(self, model: str, stream: bool, said: str = STOP_SAID) -> None:
            """The whole "Stopped." reply (or ``said``), to a caller that has had nothing yet."""
            out = stopped_body(model, stream, said)
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream" if stream else "application/json")
            self.send_header("Content-Length", str(len(out)))
            self.send_header("Connection", "close")
            self.end_headers()
            self._write(out)
            self.close_connection = True

        def _health(self) -> None:
            # Tests the model server's connection (a few seconds at most), so agents waiting for
            # it and the dashboard learn when it is back without sending a model request.
            # An off LM Studio drops connections rather than refusing them, so the probe runs its
            # whole timeout; the dashboard asks with a 3 s limit and, given the full 3 s connect
            # timeout here, hung up first and showed the guard itself as down (and lost the queue).
            try:
                socket.create_connection((host, port), timeout=min(connect_timeout, HEALTH_PROBE)).close()
                if state["off"]:
                    print("model server answering again", flush=True)
                state["off"], state["off_since"], state["known_off_at"] = False, None, -known_off
            except OSError:
                if not state["off"]:
                    state["off"], state["off_since"] = True, time.time()
            now = time.monotonic()
            running = [{"seconds": round(now - r["since"]), "who": r["who"], "thinking_chars": r["watch"].chars,
                        "answer_chars": r["watch"].answer, "loop_ratio": round(r["watch"].worst, 1)}
                       for r in list(live.values())]
            out = json.dumps({"ok": True, "model_server_off": state["off"],
                              "off_since": state["off_since"], "hold": hold.view(), "busy": busy_now(), "queue": gate.view(), "live": running,
                              "test_agents": sorted(test_names), "test_model": tests_model() or None,
                              "test_fixes": test_fixes.view() or None,
                              "doing": [doing_view(d, now) for d in list(doing.values())], "tools": tools_view(tools, now),
                              "turns": turns_view(turns, now), "recent": list(recent),
                              "warm": warmer.view()}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(out)))
            self.send_header("Connection", "close")
            self.end_headers()
            self._write(out)

        def _write(self, data: bytes) -> None:
            """A caller that gave up and hung up is not an error worth a traceback."""
            try:
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError):
                self.close_connection = True

        def _connect(self, deadline: float):
            """A socket to the model server, trying every few seconds until ``deadline``; or None."""
            while True:
                try:
                    sock = socket.create_connection((host, port), timeout=connect_timeout)
                except OSError:
                    if not state["off"]:
                        state["off"], state["off_since"] = True, time.time()
                        print("model server not answering; requests wait up to a minute", flush=True)
                    if time.monotonic() + retry_every > deadline:
                        return None
                    sleep(retry_every)
                    continue
                if state["off"]:
                    print("model server answering again", flush=True)
                state["off"], state["off_since"], state["known_off_at"] = False, None, -known_off
                return sock

        def _pass(self) -> None:
            try:
                return self._pass_one()
            finally:
                PROFILES.over(None)                 # the test's own fixes were for that request only

        def _for_test(self, body: bytes) -> bool:
            """Whether a request may get the test's own version of a fix (TEST_FIXES_PATH): the bench agent's own,
            by its name, only. Not one that names no agent: during a hold those for the household's model may be the
            household's own small calls, and a with-and-without proof must never reach them."""
            whose = agent_of(body)
            return bool(whose) and whose.lower() in test_names

        def _pass_one(self) -> None:
            self.close_connection = True
            PROFILES.over(None)
            self._acted, self._heal, self._healed = [], {}, 0     # the model profile's fixes that acted (15 Dec)
            self._test_fix = []
            via_test = self.path.startswith(TEST_PATH + "/")     # the model test's own door (see TEST)
            as_agent = False                                     # ...the one with the profile's fixes (TEST_AGENT)
            if via_test:
                self.path = self.path[len(TEST_PATH):]
                if self.path.startswith(TEST_AGENT + "/"):
                    self.path, as_agent = self.path[len(TEST_AGENT):], True
            if self.command == "POST" and self.path == DROP_PATH:
                return self._drop()
            if self.command in ("POST", "DELETE") and self.path == HOLD_PATH:
                return self._hold()
            if self.command == "POST" and self.path == TEST_MODEL_PATH:
                return self._test_model()
            if self.command == "POST" and self.path == TEST_FIXES_PATH:
                return self._test_fixes()
            if self.command == "GET" and self.path == HEALTH_PATH:
                try:
                    return self._health()
                except (BrokenPipeError, ConnectionResetError):
                    return None                     # the caller gave up (see _health)
            if self.command == "POST" and self.path == CANCEL_PATH:
                return self._cancel()
            body = self._body()
            full, short = body, False
            if self.command == "POST" and via_test and not as_agent:
                self._key = body_key(body)           # passed on as sent: the test measures the model, not the guard
            elif self.command == "POST":
                mine = test_fixes.get(model_of(body))
                if mine is not None and (as_agent or self._for_test(body)):
                    PROFILES.over(mine)              # the test's with-or-without version of a fix, this request only
                    self._test_fix = [f["id"] + (":on" if f["on"] else ":off") for f in mine]
                    test_fixes.hit(model_of(body))
                full = add_presence_penalty(self.path, fix_reasoning(self.path, quick_for_speaker(self.path, body), options_for, pc_level,
                                                                     self._acted), self._acted)
                body = short_for_speaker(self.path, full)   # a short speaker turn: its own prompt, its tools
                short = body is not full
                now = time.monotonic()
                for k in [k for k, at in looped.items() if now - at > LOOP_MEMORY]:
                    looped.pop(k, None)
                self._key = body_key(body)
                if is_chat(self.command, self.path) and self._key in looped:
                    body = warm_after_loop(body, warmer_by(model_of(body)))       # hermes asking again after a loop cut
                if is_chat(self.command, self.path) and PROFILES.fix(model_of(body), "heal_tool_calls"):
                    self._heal = heal_tools(body)      # a tool call written as text becomes one (15 Dec)
            if not is_chat(self.command, self.path) or time.monotonic() - state["known_off_at"] < known_off:
                if is_chat(self.command, self.path):    # refused at once, the model known to be off: counted (9 Dec), under
                    # a name of its own so nothing that adds up the "chat" lines (tokens, cost) takes it for a reply
                    log(json.dumps({"event": "chat_off", "at": time.strftime("%Y-%m-%d %H:%M:%S"),
                                    "who": WHO.get(priority(body), "person"), **({"agent": agent_of(full)} if agent_of(full) else {})}), flush=True)
                return self._forward(body)          # lookups, and "the model is off" answers, never queue
            options_for("")                          # keeps the window and slots fresh (every ten minutes)
            tokens, prio = estimate(body, self._acted), priority(body)
            self._who, whose = WHO.get(prio, "person"), agent_of(full)
            parent = sub_of(body)
            if parent is not None:                   # a sub-agent's request: with scheduled work, named as its parent's
                prio, self._who, whose = SCHEDULED, SUB, whose or parent
            # A person's turn only (a scheduled job's tools are not the chat's): the tool this request brings the
            # result of; a request that brings none is a new message, and what the turn before did is forgotten.
            test = via_test or (bool(whose) and whose.lower() in test_names)
            by_model = False
            if not test and not whose and parent is None and prio != SPEAKER:
                # no name on it: the test's when it asks for exactly the model the test says it is running now
                asked, running = plain_model(model_of(body)), tests_model()
                test = by_model = bool(asked) and asked == running
            if test:                                 # the model test: behind everything of the household's
                prio, self._who = TEST, WHO[TEST]
            self._tools_of = whose if whose and prio == PERSON and parent is None else ""
            if self._tools_of:
                at_tool = tool_of(full)
                if at_tool:
                    tools[self._tools_of] = {"tool": at_tool, "at": time.monotonic()}
                else:
                    tools.pop(self._tools_of, None)
            # Which turn this request belongs to, and its number in it (see turn_step). A sub-agent's request goes
            # with its parent's turn, uncounted.
            turn = turn_step(turns, whose, turn_mark(full), time.time(), time.monotonic()) if self._tools_of else None
            if turn is None and parent is not None and whose in turns:
                turn = (turns[whose]["started"], None)
            # The whole prompt stays the one kept warm (a turn handed over from short needs it); a short request
            # does not wait for its warm-up: it does not read it.
            spoken = warmer.saw(full, self.headers.get("Authorization"), self.path)
            held = warmer.hold(spoken) if spoken and not short else 0.0
            model, streamed = model_of(body), is_streamed(body)
            now = time.monotonic()
            for k in [k for k, at in stopped.items() if now - at > STOP_MEMORY]:
                stopped.pop(k, None)
            if self._key in stopped:                 # the request someone stopped, sent again: the same answer
                warmer.ended()
                return self._stopped(model, streamed)
            watched = drop_gone == "all" or (drop_gone == "test" and test)
            # Its agent parks a refusal and does the work later (see BUSY_CODE); a sub-agent's request and one that
            # names no such agent wait in the line as before.
            can_park = not test and parent is None and bool(whose) and parks(full)
            try:
                ticket, waited, forced = gate.enter(tokens, prio, speaker_wait if prio == SPEAKER else None, whose,
                                                        SUB if parent is not None and not test else "",
                                                        alive=(lambda: not hung_up(self.connection)) if watched else None,
                                                        alive_held=(lambda: not hung_up(self.connection)) if drop_gone != "off" else None,
                                                        parks=can_park)
            except Busy as b:                        # held for the test, or the line too long: parked by its agent
                warmer.ended()
                log(json.dumps({"event": "chat_busy", "at": time.strftime("%Y-%m-%d %H:%M:%S"), "who": self._who,
                                "reason": b.reason, **({"agent": whose} if whose else {})}), flush=True)
                return self._busy(b.reason)
            except Held:                             # the model is the test's for now: the speaker says so at once
                warmer.ended()
                log(json.dumps({"event": "chat_held", "at": time.strftime("%Y-%m-%d %H:%M:%S"), "who": self._who,
                                **({"agent": whose} if whose else {})}), flush=True)
                return self._stopped(model, streamed, hold_said(hold.view()))
            except Gone:                             # its caller gave up while it waited: nothing to answer, nobody to hear
                warmer.ended()
                log(json.dumps({"event": "chat", "at": time.strftime("%Y-%m-%d %H:%M:%S"), "who": self._who,
                                **({"agent": whose} if whose else {}), "est_tokens": tokens, "status": "gone",
                                "seconds": 0.0}), flush=True)
                return None
            except Cancelled:                        # stopped while it waited its turn
                stopped[self._key] = time.monotonic()
                warmer.ended()
                log(json.dumps({"event": "chat", "at": time.strftime("%Y-%m-%d %H:%M:%S"), "who": self._who,
                                **({"agent": whose} if whose else {}), "est_tokens": tokens, "status": "stopped",
                                "seconds": 0.0}), flush=True)
                return self._stopped(model, streamed)
            began, alongside = time.monotonic(), len(gate.running) - 1
            self._doing = doing[ticket] = {"id": ticket, "since": began, "who": self._who, "agent": whose,
                                           "est_tokens": tokens, "waited_s": round(waited, 1), "first": None,
                                           "watch": None, "sock": None, "stop": False, "sent": False,
                                           "model": model, "stream": streamed, "yield": False, "watched": watched}
            record = {"speaker": True, **({"held_s": round(held, 1)} if held >= 0.1 else {})} if spoken else {}
            back, back_failed = tools_back(full)       # the tools this request brings the results of (names only)
            if back:
                record["tools_back"] = back
            if back_failed:
                record["tools_failed"] = back_failed
            if model:
                record["m"] = model[:80]
            if short:
                record["short"] = True
            if by_model:                             # taken for the test's by the model it asked for, not by a name
                record["by_model"] = True
            if whose and not test:                    # what this agent's prompt is made of (names and sizes only)
                shape = prompt_shape(body)            # ``body``: what is sent (a short speaker turn: its short prompt)
                if shape:
                    record["shape"] = shape
            try:
                # Loaded, and at its window, before LM Studio would load it by itself (Loader).
                fixed = loader.ensure(model_of(body), alone=alongside == 0)
                if fixed:
                    record["model"] = fixed
                    options["at"] = -OPTIONS_TTL     # the window may have changed: the queue looks again
                record.update(self._forward(body) or {})
                if record.get("status") == "loop_cut":
                    f = PROFILES.fix(model_of(body), "loop_watch")
                    if f:
                        self._acted.append(f["id"])
            finally:
                gate.leave(ticket)
                was = doing.pop(ticket, None) or {}
                warmer.ended()
                line = {"event": "chat", "at": time.strftime("%Y-%m-%d %H:%M:%S"),
                        "who": self._who, **({"agent": whose} if whose else {}), "est_tokens": tokens,
                        "waited_s": round(waited, 1), "forced": forced, "alongside": alongside,
                        "seconds": round(time.monotonic() - began, 1), **record}
                if self._healed:                 # tool calls written as text, made real (15 Dec)
                    line["healed"] = self._healed
                    f = PROFILES.fix(model, "heal_tool_calls")
                    self._acted.append(f["id"] if f else "guard-heal-tool-calls")
                if self._test_fix:               # the test's own version of a fix, for its with-and-without proof
                    line["test_fixes"] = self._test_fix
                if as_agent:                     # the test's door with the profile's fixes (TEST_AGENT)
                    line["door"] = "agent"
                if self._acted:                  # the model profile's fixes that acted on this request (15 Dec)
                    line["fixes"] = list(dict.fromkeys(self._acted))
                if was.get("first"):             # how long the model read the prompt before its first word
                    line["first_s"] = round(was["first"] - began, 1)
                if test and line.get("tool"):    # the test's "did it call a tool it was offered" (names only)
                    line["tool_ok"] = line["tool"] in offered_tools(body)
                recent.append({"id": ticket, "ended": time.time(), **{k: line.get(k) for k in (
                    "who", "agent", "waited_s", "seconds", "first_s", "prompt_tokens", "completion_tokens", "status")},
                    **({"cut": True} if line.get("cut") else {}),
                    # what the model test reads to tell a failing model (gateway/testing_ground.py Watch)
                    **({k: line[k] for k in ("m", "calls", "tool", "tool_ok") if k in line} if test else {}),
                    **recent_turn(turn, line)})
                del recent[:-RECENT]
                keep_recent(state_dir, recent)
                log(json.dumps(line), flush=True)

        def _forward(self, body: bytes):
            """Send the request on and stream the reply back. Returns what is known about the reply."""
            # Only model requests wait; lookups (model lists, health) get their answer at once.
            known = time.monotonic() - state["known_off_at"] < known_off
            deadline = time.monotonic() + (wait if self.command == "POST" and not known else 0)
            while True:
                sock = self._connect(deadline)
                if sock is None:
                    if self.command == "POST" and not known:
                        state["known_off_at"] = time.monotonic()
                    print(f"model server off: {self.command} {self.path.split('?')[0]} refused", flush=True)
                    self._off()
                    return {"status": "model_off"}
                conn = http.client.HTTPConnection(host, port)
                conn.sock = sock
                mine = getattr(self, "_doing", None) if is_chat(self.command, self.path) else None
                if mine is not None:
                    mine["sock"] = sock              # POST /guard/cancel closes it: the model server stops writing
                try:
                    if mine is not None and (mine["yield"] or mine["stop"]):
                        raise OSError("stopped before it was sent")
                    sock.settimeout(read_timeout)
                    headers = {k: v for k, v in self.headers.items() if k.lower() not in HOP}
                    headers["Host"] = f"{host}:{port}"
                    headers["Connection"] = "close"
                    conn.request(self.command, self.path, body=body or None, headers=headers)
                    if mine is not None and mine.get("watched"):
                        # The model reads the prompt in silence, for minutes on a slow one: a caller that hangs up
                        # meanwhile is noticed here, and the model server stops when its connection closes.
                        until, caller = time.monotonic() + read_timeout, self.connection
                        while not (mine["stop"] or mine["yield"]):
                            ready = select.select([sock] + ([caller] if caller is not None else []), [], [], 2.0)[0]
                            if sock in ready:
                                break
                            if caller in ready:
                                if hung_up(caller):
                                    raise CallerGone()
                                caller = None            # it sent something more: not a sign of anything
                            if time.monotonic() > until:
                                raise socket.timeout()
                    resp = conn.getresponse()
                    length = resp.getheader("Content-Length")
                    # The first bytes decide: LM Studio's "context full" refusal is sent again later.
                    first = resp.read() if length is not None else resp.read1(65536)
                    if is_full(first) and time.monotonic() + retry_every <= deadline:
                        print("model server context full (other requests running); trying again", flush=True)
                        conn.close()
                        sleep(retry_every)
                        continue
                    heal = self._heal if resp.status == 200 and is_chat(self.command, self.path) else {}
                    if heal and length is not None:      # a whole reply: its text may be tool calls written out
                        first, self._healed = heal_whole(first, heal)
                    self.send_response(resp.status)
                    for k, v in resp.getheaders():
                        if k.lower() not in HOP:
                            self.send_header(k, v)
                    if length is not None:
                        self.send_header("Content-Length", str(len(first)))
                    else:
                        self.send_header("Transfer-Encoding", "chunked")
                    self.send_header("Connection", "close")
                    self.end_headers()
                    tail = b""
                    watch = (loop_watch_for(model_of(body), loop_ratio, loop_window, loop_every)
                             if length is None and resp.status == 200 and is_chat(self.command, self.path) else None)
                    healer = Healer(heal) if heal and length is None else None
                    live_id = next(live_ids)
                    if mine is not None:
                        mine["first"], mine["watch"], mine["sent"] = mine["first"] or time.monotonic(), watch, True
                    if watch is not None:
                        live[live_id] = {"since": time.monotonic(), "who": getattr(self, "_who", "person"), "watch": watch}
                    try:
                        return self._stream(resp, first, length, watch, tail, healer)
                    finally:
                        live.pop(live_id, None)
                except (OSError, http.client.HTTPException) as e:
                    if mine is not None and mine["stop"]:
                        return self._end_stopped(mine)
                    if mine is not None and mine["yield"]:
                        return {"status": "yielded"}   # cut for a household request (see TEST); its caller asks again
                    if isinstance(e, CallerGone):
                        return {"status": "gone"}
                    return {"status": "dropped"}   # either side went away; closing both is all there is to do
                finally:
                    conn.close()

        def _end_stopped(self, mine: dict) -> dict:
            """Someone stopped this request: the caller gets "Stopped." (or its answer so far, properly closed)."""
            stopped[getattr(self, "_key", "")] = time.monotonic()
            self.close_connection = True
            try:
                if not mine["sent"]:
                    self._stopped(mine["model"], mine["stream"])
                elif mine["stream"]:
                    watch = mine.get("watch")
                    end = stopped_tail(mine["model"], say=not (watch is not None and watch.answer))
                    self.wfile.write(b"%x\r\n%s\r\n0\r\n\r\n" % (len(end), end))
                    self.wfile.flush()
            except OSError:
                pass
            return {"status": "stopped"}

        def _stream(self, resp, chunk, length, watch, tail, healer=None):
            """Copy the reply to the caller as it comes; cut it if its thinking loops (F33); a tool call written as
            text becomes one (``healer``, 15 Dec)."""
            whose, carry, called = getattr(self, "_tools_of", "") if resp.status == 200 else "", b"", False
            calls_a_tool, first_call = False, ""       # for anyone's request, not only a person's turn (9 Dec)

            def send(out):
                nonlocal tail, carry, calls_a_tool, first_call, called
                if not out:                # never an empty chunk: it would end the reply
                    return
                self.wfile.write(out if length is not None else b"%x\r\n%s\r\n" % (len(out), out))
                self.wfile.flush()         # streamed replies must not sit in a buffer
                tail = (tail + out)[-4096:]
                if resp.status == 200 and (whose or not calls_a_tool):   # the tool the model calls, from the moment it names it
                    name = called_in(carry + out)
                    carry = out[-_CALL_CARRY:]
                    if name:
                        calls_a_tool, first_call = True, first_call or name
                        if whose:
                            tools[whose], called = {"tool": name, "at": time.monotonic()}, True
            while chunk:
                send(healer.feed(chunk) if healer is not None else chunk)
                if length is not None:
                    break
                if watch is not None and watch.feed(chunk):
                    # No closing chunk: the caller sees a dropped stream and asks again.
                    looped[getattr(self, "_key", "")] = time.monotonic()
                    self.close_connection = True
                    if watch.why == "tool":
                        print(f"reply cut: a tool call's arguments went round in circles (x{watch.tool_worst:.1f} "
                              f"over the last {watch.window} characters, {watch.tool_chars} streamed)", flush=True)
                        return {"status": "loop_cut", "loop_ratio": round(watch.tool_worst, 1),
                                "chars": watch.tool_chars, "loop_in": "tool_args"}
                    print(f"reply cut: its thinking went round in circles (x{watch.worst:.1f} over the last "
                          f"{watch.window} characters, {watch.chars} streamed)", flush=True)
                    return {"status": "loop_cut", "loop_ratio": round(watch.worst, 1), "chars": watch.chars}
                chunk = resp.read1(65536)
            mine = getattr(self, "_doing", None)
            if mine is not None and mine.get("stop"):          # its connection was closed by /guard/cancel
                return self._end_stopped(mine)
            if mine is not None and mine.get("yield"):         # cut for a household request: no closing chunk, so
                self.close_connection = True                   # its caller sees a dropped reply and asks again
                return {"status": "yielded"}
            if healer is not None:
                send(healer.close())
                self._healed = healer.healed
            if whose and not called:   # a whole reply that calls no tool: the turn's answer
                tools.pop(whose, None)
            if length is None:
                self.wfile.write(b"0\r\n\r\n")
            extra = {"loop_ratio": round(watch.worst, 1)} if watch is not None and watch.worst else {}
            if calls_a_tool:
                extra["calls"] = True                  # this reply asks for a tool: a step of a turn, not its answer
                if getattr(self, "_who", "") == WHO[TEST]:
                    extra["tool"] = first_call
            if b'"finish_reason":"length"' in tail.replace(b" ", b""):
                extra["cut"] = True                    # the reply ran out of room before it finished
            return {"status": resp.status, **usage(tail), **extra}

        do_GET = do_POST = do_PUT = do_DELETE = _pass

    def warm_now() -> list:
        """Warm each speaker prompt that is due, one at a time, only while nothing else runs.
        Returns the log records. Never makes LM Studio load a model."""
        done = []
        for key, seed in warmer.due():
            if not gate.idle() or state["off"] or time.monotonic() - state["known_off_at"] < known_off or hold.left() > 0:
                break                                # people first; no use while it is off; and not while the test has it
            model = model_of(seed["body"])
            try:
                loaded = loader.loaded()
            except (OSError, ValueError, http.client.HTTPException):
                break
            if not any(model == k or model.endswith("/" + k) or k.endswith("/" + model) for k in loaded):
                continue                             # not loaded: warming would load it
            warmer.begin(key)
            ticket, _, _ = gate.enter(estimate(seed["body"]), SCHEDULED)
            began, record = time.monotonic(), {"status": "dropped"}
            try:
                record = send_warm(seed)
            finally:
                gate.leave(ticket)
                seconds = time.monotonic() - began
                warmer.end(key, seconds, record.get("status") == 200)
                line = {"event": "warm", "at": time.strftime("%Y-%m-%d %H:%M:%S"), "prompt": key,
                        "seconds": round(seconds, 1), "cold": seconds >= COLD_S, **record}
                log(json.dumps(line), flush=True)
                done.append(line)
        return done

    def send_warm(seed: dict) -> dict:
        """One warm-up, its answer read and dropped."""
        headers = {"Content-Type": "application/json", "Host": f"{host}:{port}", "Connection": "close"}
        if seed.get("auth"):
            headers["Authorization"] = seed["auth"]
        conn = http.client.HTTPConnection(host, port, timeout=read_timeout)
        try:
            conn.request("POST", seed.get("path") or "/v1/chat/completions", body=seed["body"], headers=headers)
            resp = conn.getresponse()
            return {"status": resp.status, **usage(resp.read()[-4096:])}
        except (OSError, http.client.HTTPException):
            return {"status": "dropped"}
        finally:
            conn.close()

    Handler.warm_now = staticmethod(warm_now)
    Handler.warmer = warmer
    return Handler


def warm_loop(handler, every: float, sleep=time.sleep) -> None:
    """The guard's background warm-ups (see :class:`Warmer`)."""
    tick = max(5.0, min(60.0, every / 4))
    while True:
        sleep(tick)
        try:
            handler.warm_now()
        except Exception as e:                       # never take the guard down
            print(f"warm-up failed: {e}", flush=True)


def main() -> int:
    upstream = os.environ["GUARD_UPSTREAM"]
    port = int(os.environ.get("GUARD_PORT", "8094"))
    warm_every = float(os.environ.get("GUARD_WARM_EVERY") or WARM_EVERY)
    server = ThreadingHTTPServer(("0.0.0.0", port), make_handler(
        upstream, connect_timeout=float(os.environ.get("GUARD_CONNECT_TIMEOUT", "3")),
        wait=float(os.environ.get("GUARD_WAIT", str(WAIT))),
        slots=int(os.environ.get("GUARD_SLOTS", str(SLOTS))),
        max_queue_wait=float(os.environ.get("GUARD_MAX_QUEUE_WAIT", str(MAX_QUEUE_WAIT))),
        loop_ratio=float(os.environ.get("GUARD_LOOP_RATIO", str(LOOP_RATIO))),
        windows=json.loads(os.environ.get("GUARD_LOAD") or "{}"), warm_every=warm_every,
        speaker_wait=float(os.environ.get("GUARD_SPEAKER_MAX_WAIT", str(SPEAKER_MAX_WAIT))),
        age_bump=float(os.environ.get("GUARD_AGE_BUMP", str(AGE_BUMP))),
        state_dir=os.environ.get("GUARD_STATE", ""),
        test_agents=[n for n in (os.environ.get("GUARD_TEST_AGENTS") or "").split("|") if n.strip()],
        test_yield=float(os.environ.get("GUARD_TEST_YIELD", str(TEST_YIELD))),
        drop_gone=os.environ.get("GUARD_DROP_GONE", "test"),
        hold_watchdog=float(os.environ.get("GUARD_HOLD_WATCHDOG", str(HOLD_WATCHDOG))),
        pc_thinking=json.loads(os.environ.get("GUARD_PC_THINKING") or "{}"),
        line_bound=float(os.environ.get("GUARD_LINE_BOUND", str(LINE_BOUND)))))
    server.daemon_threads = True
    if warm_every > 0:
        threading.Thread(target=warm_loop, args=(server.RequestHandlerClass, warm_every), daemon=True).start()
    print(f"model guard: {port} -> {upstream}", flush=True)
    server.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
