"""The agents' names as the house speaker's wake words (Voice VW.1, "Logos streaming").

Two halves, beside the speaker voices (gateway/tts_host.py):

- **The container.** ``logos-wake`` runs gateway/wake.py (image infra/wake/Dockerfile), a Wyoming
  wake word service Home Assistant streams the speaker's audio to. It listens on the LAN like
  ``logos-tts``, so it is on only when ``~/.config/logos/speaker`` says where::

      TTS_BIND=192.0.2.20      # this machine's LAN address, shared with the speaker voices
      WAKE_PORT=10400          # turns the wake words on (Wyoming's usual port for them)
      WAKE_GAIN=1              # optional: raise quiet speech before the spotter (off by default)
      WAKE_FIXED_DB=18         # optional: a steady gain in dB (0-36) for a speaker that sends its unlevelled mic

  It starts on the ``up`` of an agent that speaks on the speaker (``speaker_voice:`` or
  ``speaker_name:``).
- **The names.** Each agent's ``speaker_name:`` gives two wake words, "Hey <name>" and the bare
  name, unless ``speaker_wake:`` lists the phrases (and how strict each is)::

      speaker_name: Juno
      speaker_wake: {Hey Juno: 0.1, Juno: 0.3}       # optional; higher = harder to wake

  :func:`write_names` puts them in ``~/.local/state/logos/wake/names.json``, which the container
  reads again whenever it changes: on every ``logos-agent up`` and when the dashboard starts. A
  renamed agent wakes to its new name without training anything or restarting the container.
- **Who was called.** On a detection the container notes the agent in ``heard.json`` in the same
  folder. :func:`agent_for` is what ``POST /api/v2/voice/converse`` asks: the agent called within
  the last ``HEARD_S`` seconds (each detection used once), else the agent of the conversation the
  request continues, else None (the caller's default, Home).

Wyoming does not say which speaker streamed the audio, so "who was called" is the most recent
detection. With one speaker that is exact; with two speaking within seconds of each other it could
be the other one's.
"""
from __future__ import annotations

import hashlib
import ipaddress
import json
import asyncio
import logging
import os
import re
import socket
import threading
import time
import unicodedata
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional

logger = logging.getLogger(__name__)

CONTAINER = "logos-wake"
IMAGE = "logos-wake:1"                  # built locally from infra/wake on first use
PORT = 10400                            # inside the container; outside it is WAKE_PORT
MEMORY = "512m"                         # it uses about 100 MB; a ceiling, not a reservation
CPUS = "1"                              # it needs about a tenth of one core while listening
SETTINGS_FILE = "speaker"               # in ~/.config/logos, shared with the speaker voices
NAMES_FILE = "names.json"
HEARD_FILE = "heard.json"
#: The wake word service's verdicts on wakes it sent before its second check (gateway/wake.py note_verdict, 7 Dec).
CONFIRM_FILE = "confirm.json"
UNCONFIRMED = "unconfirmed"             # heard.json "how" of such a wake
#: How long voice/converse waits for that verdict. The check takes 0.08-0.3 s and Home Assistant's own speech-to-text
#: of the request takes longer, so it is nearly always there already; without one by then, the request is answered.
CONFIRM_WAIT_S = 1.5
TEST_WORDS_FILE = "test.jsonl"          # gateway/wake.py TEST_LOG: no longer written, deleted when found
#: Agents whose wake words are ignored for now: their person is recording a voice message to them in Logos
#: (28 Nov: someone said their agent's wake word into their phone and the house speaker answered). {"agents": {name: until}}.
QUIET_FILE = "quiet.json"
QUIET_WHILE_S = 10.0     # refreshed every few seconds while the recording goes on
QUIET_AFTER_S = 4.0      # after it stops: the speaker has heard the end of it by then
SERVER_FILE = Path(__file__).with_name("wake.py")
BUILD_DIR = Path(__file__).resolve().parent.parent / "infra" / "wake"

STOP_THRESHOLD = 0.25                   # "Stop", only while a timer rings (gateway/timers_api.py)
HEY_THRESHOLD = 0.10                   # "Hey Finn": two words, hard to say by accident (measured 27 Nov)
BARE_THRESHOLD = 0.25                   # "Finn": one word, so stricter
HEARD_S = 30.0                          # wake word to question: speaking plus speech-to-text
CONVERSATION_S = 600.0                  # a follow-up keeps the agent it started with

_lock = threading.Lock()
_used: set = set()                      # detections already given to a request ("at" values)
_conversations: Dict[str, tuple] = {}   # Home Assistant conversation id -> (agent, until)
_last_woken = 0.0                       # when a request last came with a fresh wake word detection
_last_row: Optional[dict] = None        # and which phrase it was, how it was heard


class WakeError(Exception):
    pass


def uses_wake(agent: Mapping[str, Any]) -> bool:
    return bool(str(agent.get("speaker_name") or "").strip())


def _home(env: Mapping[str, str]) -> Path:
    return Path(env.get("HOME") or os.path.expanduser("~"))


def config_dir(env: Mapping[str, str]) -> Path:
    return Path(env.get("XDG_CONFIG_HOME") or _home(env) / ".config") / "logos"


def state_dir(env: Optional[Mapping[str, str]] = None) -> Path:
    env = os.environ if env is None else env
    return Path(env.get("XDG_STATE_HOME") or _home(env) / ".local" / "state") / "logos" / "wake"


def _parse_env(text: str) -> dict:
    return {k.strip(): v.split("#", 1)[0].strip() for k, v in
            (l.split("=", 1) for l in text.splitlines() if "=" in l and not l.strip().startswith("#"))}


def settings(env: Optional[Mapping[str, str]] = None) -> Optional[Dict[str, Any]]:
    """``{"bind", "port", "gain"}`` (and ``"fixed_db"`` when set) from ~/.config/logos/speaker; None when the wake words are off (no
    file, or no WAKE_PORT in it)."""
    env = os.environ if env is None else env
    path = config_dir(env) / SETTINGS_FILE
    try:
        values = _parse_env(path.read_text())
    except OSError:
        return None
    if not values.get("WAKE_PORT"):
        return None
    bind = values.get("WAKE_BIND") or values.get("TTS_BIND", "")
    try:
        ipaddress.ip_address(bind)
    except ValueError:
        raise WakeError(f"{path}: TTS_BIND (or WAKE_BIND) must be an IP address, not {bind!r}")
    try:
        port = int(values["WAKE_PORT"])
    except ValueError:
        port = 0
    if not 1 <= port <= 65535:
        raise WakeError(f"{path}: WAKE_PORT must be a port number")
    out = {"bind": bind, "port": port, "gain": values.get("WAKE_GAIN", "0") == "1"}
    # A steady gain before the spotter (gateway/wake.py fixed_db): only there when set, so the container of an
    # install without it is not restarted for it.
    try:
        fixed = max(0.0, min(float(values.get("WAKE_FIXED_DB") or 0), 36.0))
    except ValueError:
        raise WakeError(f"{path}: WAKE_FIXED_DB must be a number of dB (0 to 36)")
    if fixed:
        out["fixed_db"] = fixed
    return out


# ── The names ──────────────────────────────────────────────────────────────────────────────

def _id(phrase: str) -> str:
    """The same id the container gives the phrase (gateway/wake.py phrase_id)."""
    t = unicodedata.normalize("NFKD", phrase)
    t = "".join(c for c in t if not unicodedata.combining(c)).lower()
    return re.sub(r"[^a-z0-9]+", "_", re.sub(r"[^a-z' ]+", " ", t)).strip("_")


def phrases_of(name: str, definition: Mapping[str, Any]) -> List[dict]:
    """The wake words of one agent: ``[{"phrase", "agent", "threshold"}]``."""
    spoken = " ".join(str(definition.get("speaker_name") or "").split())
    if not spoken:
        return []
    wake = definition.get("speaker_wake")
    if isinstance(wake, Mapping) and wake:
        items = list(wake.items())
    elif isinstance(wake, (list, tuple)) and wake:
        items = [(p, None) for p in wake]
    else:
        items = [(f"Hey {spoken}", None), (spoken, None)]
    out = []
    for phrase, threshold in items:
        phrase = " ".join(str(phrase or "").split())
        if not _id(phrase):
            continue
        if threshold is None:
            threshold = BARE_THRESHOLD if len(phrase.split()) == 1 else HEY_THRESHOLD
        try:
            threshold = float(threshold)
        except (TypeError, ValueError):
            raise WakeError(f"agents/{name}.yaml: speaker_wake: {phrase!r} needs a number, like 0.3")
        out.append({"phrase": phrase, "agent": name, "threshold": threshold})
        if checked_bare(phrase):
            out[-1]["check"] = True
    return out


CHECK_LETTERS = 5                       # a bare name this long, and no ordinary word, may have the second check


def checked_bare(phrase: str) -> bool:
    """Whether a bare name may wake through the second check (gateway/wake.py second_check): one word of at least
    :data:`CHECK_LETTERS` letters that is not a common English or French word ("Alexa"; not "Finn", "Mira" or
    "Home"). 6 Dec: "Alexa" from one person of the house woke the speaker 6 times in 16 though speech-to-text
    wrote "Alexa" every time. Short names sound like too many words, and an ordinary word is said in conversation."""
    words = phrase.split()
    word = _id(phrase)
    if len(words) != 1 or len(word) < CHECK_LETTERS or not word.isalpha():
        return False
    try:
        from gateway import household_words
        common = household_words.common_words()
        return bool(common) and word not in common
    except Exception as e:                  # no list: no second check for a bare name
        logger.warning("wake words: common words not read: %s", type(e).__name__)
        return False


def all_phrases(definitions: Mapping[str, Mapping[str, Any]]) -> List[dict]:
    """Every agent's wake words. A phrase two agents claim goes to neither (it would be a guess)."""
    rows = [r for name in sorted(definitions) for r in phrases_of(name, definitions[name])]
    owners: Dict[str, set] = {}
    for r in rows:
        owners.setdefault(_id(r["phrase"]), set()).add(r["agent"])
    clash = {k for k, v in owners.items() if len(v) > 1}
    for k in sorted(clash):
        logger.warning("wake words: %r is the name of more than one agent (%s); it wakes none",
                       k, ", ".join(sorted(owners[k])))
    seen, out = set(), []
    for r in rows:
        k = _id(r["phrase"])
        if k not in clash and k not in seen:
            seen.add(k)
            out.append(r)
    return out


def definitions_of(runtime: Any) -> Dict[str, Mapping[str, Any]]:
    out = {}
    for name in runtime.defined():
        try:
            out[name] = runtime.load(name)
        except Exception as e:          # one broken definition must not silence the others
            logger.warning("wake words: skipped %s: %s", name, e)
    return out


def answering(definitions: Mapping[str, Mapping[str, Any]], env: Optional[Mapping[str, str]] = None) -> Dict[str, Mapping[str, Any]]:
    """The agents whose names may wake the speaker: all of them, less any whose "Answers at the speaker" the household
    admin turned off in Settings › Permissions (gateway/permission_table.py). Its names leave names.json, so nothing
    wakes it; the wake service reads the file again by itself. With no table: every agent, as before."""
    try:
        from gateway import permission_table
        off = {n for n, lv in permission_table.speaker_levels(os.environ if env is None else env).items()
               if lv.get("answers") == "none"}
    except Exception as e:                  # a table that cannot be read turns nothing off
        logger.warning("wake words: permissions not read: %s", type(e).__name__)
        off = set()
    return {n: d for n, d in definitions.items() if n not in off}


#: Wake words that are not names, for a while: "Stop" while a timer rings (2 Dec: stopping a timer must not need
#: the agent's name). Set by gateway/timers_api.py, written into names.json with the names; a speaker picks them up
#: when its next listening starts (after each announcement), and loses them the same way.
_extra: List[dict] = []


def set_extra(rows: List[dict]) -> None:
    _extra[:] = [dict(r) for r in rows]


def stop_ids() -> set:
    """The phrase ids of the wake words that stop a ringing timer (whether or not they are on now)."""
    from gateway import timers_api
    return {_id(p) for p in timers_api.STOP_PHRASES}


def drop_test_words(env: Optional[Mapping[str, str]] = None) -> bool:
    """Delete the words file wake-word test mode wrote before 4 Dec (``test.jsonl``): test mode now keeps what it
    heard in the container's memory only (gateway/wake.py TestLog). True if there was one."""
    try:
        (state_dir(env) / TEST_WORDS_FILE).unlink()
        return True
    except FileNotFoundError:
        return False
    except OSError:
        return False


def write_names(runtime: Any, env: Optional[Mapping[str, str]] = None, create: bool = False) -> Optional[List[dict]]:
    """Write names.json from the agents' definitions. Nothing to do (None) where the wake words are
    not set up, unless ``create`` (the container's ``up``)."""
    folder = state_dir(env)
    if not folder.is_dir():
        if not create:
            return None
        folder.mkdir(parents=True, exist_ok=True)
    folder.chmod(0o755)
    phrases = all_phrases(answering(definitions_of(runtime), getattr(runtime, "env", None) or env))
    try:                                   # each phrase's learned threshold/boost, within bounds (gateway/wake_tune.py)
        from gateway import wake_tune
        phrases = wake_tune.apply(phrases, env)
    except Exception as e:
        logger.warning("wake words: tuning not applied: %s", type(e).__name__)
    taken = {_id(p["phrase"]) for p in phrases}
    phrases = phrases + [{k: v for k, v in r.items() if k != "stop"} for r in _extra if _id(r["phrase"]) not in taken]
    path = folder / NAMES_FILE
    text = json.dumps({"phrases": phrases}, indent=1, ensure_ascii=False)
    if not path.exists() or path.read_text() != text:          # the container reloads on a change
        tmp = folder / (NAMES_FILE + ".tmp")
        tmp.write_text(text)
        tmp.chmod(0o644)
        os.replace(tmp, path)
    return phrases


# ── Who was called ─────────────────────────────────────────────────────────────────────────

def _heard(env: Optional[Mapping[str, str]]) -> List[dict]:
    try:
        data = json.loads((state_dir(env) / HEARD_FILE).read_text())
    except (OSError, ValueError):
        return []
    rows = data.get("heard") if isinstance(data, dict) else None
    return [r for r in rows or [] if isinstance(r, dict) and r.get("agent")]


def agent_for(conversation_id: str = "", env: Optional[Mapping[str, str]] = None,
              now: Optional[float] = None) -> Optional[str]:
    """The agent a speaker request is for: the one whose name was just heard, else the one this
    conversation started with, else None. Never raises."""
    global _last_woken, _last_row
    now = time.time() if now is None else now
    try:
        with _lock:
            for k in [k for k, (_, until) in _conversations.items() if until < now]:
                del _conversations[k]
            fresh = [r for r in _heard(env) if 0 <= now - float(r.get("at") or 0) <= HEARD_S
                     and float(r["at"]) not in _used]
            if fresh:
                row = max(fresh, key=lambda r: float(r["at"]))
                _used.update(float(r["at"]) for r in fresh)    # older ones were superseded
                if len(_used) > 200:
                    _used.difference_update(sorted(_used)[:100])
                agent = str(row["agent"])
                _last_woken = now
                _last_row = {"id": str(row.get("id") or ""), "agent": agent, "how": str(row.get("how") or "spotter"),
                             "at": now, "heard_at": float(row["at"]),     # heard_at: for the turn's timing
                             "wake": str(row.get("wake") or "")}          # an unconfirmed wake's id (verdict)
                logger.info("voice: woken by %r -> %s", str(row.get("phrase") or "")[:40], agent)
                if conversation_id:
                    _conversations[conversation_id] = (agent, now + CONVERSATION_S)
                return agent
            held = [(a, t) for a, t in _pressed if 0 <= now - t <= PRESS_S]
            if held:                                      # the button held to talk: as if its name was heard
                _pressed.clear()
                agent = str(held[-1][0])
                _last_woken = now
                _last_row = {"id": "", "agent": agent, "how": "button", "at": now, "heard_at": float(held[-1][1])}
                logger.info("voice: the button held -> %s", agent)
                if conversation_id:
                    _conversations[conversation_id] = (agent, now + CONVERSATION_S)
                return agent
            hit = _conversations.get(conversation_id) if conversation_id else None
            if hit:
                _conversations[conversation_id] = (hit[0], now + CONVERSATION_S)
                return hit[0]
    except Exception as e:
        logger.warning("voice: could not tell which agent was called: %s", e)
    return None


def peek_agent(env: Optional[Mapping[str, str]] = None, now: Optional[float] = None) -> Optional[str]:
    """The agent :func:`agent_for` would hand the next request to because its name was just heard or the button
    held, without using the detection up: for asking about a request while it is still being heard
    (gateway/voice_complete.py). None when nothing fresh woke the speaker (a follow-up is told apart by its
    conversation, which is not known yet). Changes nothing; never raises."""
    now = time.time() if now is None else now
    try:
        with _lock:
            fresh = [r for r in _heard(env) if 0 <= now - float(r.get("at") or 0) <= HEARD_S
                     and float(r["at"]) not in _used]
            if fresh:
                return str(max(fresh, key=lambda r: float(r["at"]))["agent"])
            held = [a for a, t in _pressed if 0 <= now - t <= PRESS_S]
            return str(held[-1]) if held else None
    except Exception:
        return None


def verdict(wake: str, env: Optional[Mapping[str, str]] = None) -> Optional[dict]:
    """The wake service's verdict row on the unconfirmed wake ``wake`` ({"confirmed": true | false | null, …}), or None
    while there is none yet. Never raises."""
    if not wake:
        return None
    try:
        data = json.loads((state_dir(env) / CONFIRM_FILE).read_text())
    except (OSError, ValueError):
        return None
    rows = data.get("verdicts") if isinstance(data, dict) else None
    return next((r for r in reversed(rows or []) if isinstance(r, dict) and r.get("wake") == wake), None)


async def wait_verdict(wake: str, cap: Optional[float] = None, env: Optional[Mapping[str, str]] = None,
                       step: float = 0.03) -> Optional[bool]:
    """Whether the unconfirmed wake ``wake`` was the name, waiting up to ``cap`` (:data:`CONFIRM_WAIT_S`) for the
    verdict: True, False ("not the name"), or None (no verdict in time, or speech-to-text did not answer the check;
    the caller then answers, as for a confirmed wake)."""
    cap = CONFIRM_WAIT_S if cap is None else cap
    deadline = time.monotonic() + max(0.0, cap)
    while True:
        row = await asyncio.to_thread(verdict, wake, env)
        if row is not None:
            got = row.get("confirmed")
            return got if isinstance(got, bool) else None
        if time.monotonic() >= deadline:
            return None
        await asyncio.sleep(step)


_stops_seen: set = set()                # stop-phrase detections the ringing loop has acted on ("at" values)


def stop_heard(since: float, env: Optional[Mapping[str, str]] = None, any_name: bool = False) -> bool:
    """A stop phrase ("Stop", only a wake word while a timer rings) was detected at or after ``since`` and not acted on
    yet. Read by gateway/timers_api.py's ringing loop, which stops the timer at once. Leaves the detection for
    :func:`agent_for` (the speaker's run still ends with "Timer stopped."). ``any_name`` (7 Dec, speaker test
    name_stops_ring): an agent's name counts too."""
    ids = stop_ids()
    with _lock:
        rows = [r for r in _heard(env)
                if (any_name or str(r.get("id") or "") in ids or _id(str(r.get("phrase") or "")) in ids)
                and float(r.get("at") or 0) >= since and float(r["at"]) not in _stops_seen]
        new = []
        for r in rows:
            if r.get("how") == UNCONFIRMED:
                # Woken on a "maybe" (7 Dec): acted on once the second check says it was the phrase (or could not
                # tell); "not the phrase" is passed over; no verdict yet waits for the next look.
                got = (verdict(str(r.get("wake") or ""), env) or {"confirmed": "pending"}).get("confirmed")
                if got == "pending":
                    continue
                if got is False:
                    _stops_seen.add(float(r["at"]))
                    continue
            new.append(float(r["at"]))
        _stops_seen.update(new)
        if len(_stops_seen) > 100:
            _stops_seen.difference_update(sorted(_stops_seen)[:50])
    return bool(new)


# ── The speaker's button (3 Dec): "Hold" talks to an agent without its name ──────────

PRESS_S = 20.0                          # the press to the words: the speaker's "Yes?", then speaking
_pressed: List[tuple] = []              # [(agent, at)]: a hold of the button, waiting for its words


def press(agent: str, now: Optional[float] = None) -> None:
    """The speaker's button was held to talk to ``agent``: the next request (within ``PRESS_S``) goes to it, as if its
    name had woken the speaker (gateway/speaker_button.py)."""
    now = time.time() if now is None else now
    with _lock:
        _pressed[:] = [(agent, now)]


def in_use(env: Optional[Mapping[str, str]] = None) -> bool:
    """The speaker wakes to the agents' names here (the wake service has heard one at least once)."""
    return bool(_heard(env))


def woken_since(t: float) -> bool:
    """A fresh wake word detection was handed out at or after ``t`` (wall clock)."""
    return _last_woken >= t


def last_detection(since: float) -> Optional[dict]:
    """The detection handed out at or after ``since``: ``{id, agent, how, at, heard_at, wake}`` (how: spotter, recheck,
    unconfirmed (its second check runs alongside: :func:`wait_verdict` on ``wake``) or button; at: when it was handed out; heard_at: when the wake word was heard or the button pressed)."""
    return dict(_last_row) if _last_row and _last_row["at"] >= since else None


def forget() -> None:
    with _lock:
        _used.clear()
        _conversations.clear()
        _pressed.clear()
        _stops_seen.clear()


# ── The container ──────────────────────────────────────────────────────────────────────────

def can_connect(address: tuple, timeout: float = 2.0) -> bool:
    try:
        with socket.create_connection(address, timeout=timeout):
            return True
    except OSError:
        return False


class WakeHost:
    """``runtime`` is an :class:`~gateway.agent_runtime.AgentRuntime`."""

    def __init__(self, runtime: Any, env: Optional[Mapping[str, str]] = None,
                 probe: Callable[[tuple], bool] = can_connect, user: Optional[str] = None):
        self.rt, self.env, self.probe = runtime, (os.environ if env is None else env), probe
        # It writes heard.json in a folder only this user may write, so it runs as this user.
        self.user = user or f"{os.getuid()}:{os.getgid()}"

    def running(self) -> bool:
        out = self.rt.run(["docker", "ps", "--filter", f"name=^{CONTAINER}$", "--format", "{{.Names}}"],
                          check=False)
        return CONTAINER in out.split()

    def _label(self) -> str:
        return self.rt.run(["docker", "inspect", CONTAINER, "-f",
                            '{{index .Config.Labels "logos.wake.stamp"}}'], check=False).strip()

    def ensure_image(self) -> bool:
        if self.rt.runner.run(["docker", "image", "inspect", IMAGE]).returncode == 0:
            return False
        self.rt.run(["docker", "build", "-q", "-t", IMAGE, str(BUILD_DIR)])
        return True

    def up(self) -> Optional[bool]:
        """Write the names, then start or update the container. None when the wake words are off,
        True when it was (re)started, False when it was already running as it should."""
        conf = settings(self.env)
        drop_test_words(self.env)
        if conf is None:
            write_names(self.rt, self.env)        # if it was on before, keep its names right
            return None
        write_names(self.rt, self.env, create=True)
        folder = state_dir(self.env)
        dockerfile = (BUILD_DIR / "Dockerfile").read_text()
        # The second check goes to Logos speech-to-text, when it is on (gateway/wake.py, gateway/stt.py).
        try:
            from gateway import stt_host
            stt = stt_host.settings(self.env)
        except Exception:
            stt = None
        check = f"{'172.17.0.1' if stt and stt['bind'] in ('0.0.0.0', '::') else (stt or {}).get('bind')}:{stt['port']}" if stt else ""
        # 8 Dec: and the audio around each wake, with a key speech-to-text knows too (gap-free start).
        try:
            fill = stt_host.fill_key(self.env) if stt else ""
        except Exception:
            fill = ""
        stamp = hashlib.sha256((json.dumps(conf, sort_keys=True) + self.user + SERVER_FILE.read_text()
                                + dockerfile + check + fill).encode()).hexdigest()[:16]
        if self.running() and self._label() == stamp:
            return False
        self.ensure_image()
        self.rt.run(["docker", "rm", "-f", CONTAINER], check=False)
        self.rt.run(["docker", "run", "-d", "--name", CONTAINER, "--restart", "unless-stopped",
                     "--label", f"logos.wake.stamp={stamp}", "--user", self.user,
                     "--memory", MEMORY, "--cpus", CPUS, "--read-only", "--tmpfs", "/tmp",
                     "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
                     # It never calls out: no resolver (which also stops onnxruntime's telemetry).
                     "--dns", "127.0.0.1",
                     "-p", f"{conf['bind']}:{conf['port']}:{PORT}",
                     "-v", f"{folder}:/state", "-v", f"{SERVER_FILE}:/app/wake.py:ro",
                     "-e", "WAKE_STATE=/state", "-e", f"WAKE_PORT={PORT}", "-e", "HOME=/tmp",
                     *(["-e", f"WAKE_CHECK={check}"] if check else []),
                     *(["-e", f"WAKE_FILL_KEY={fill}"] if check and fill else []),
                     "-e", f"WAKE_GAIN={1 if conf.get('gain') else 0}",
                     *(["-e", f"WAKE_FIXED_DB={conf['fixed_db']:g}"] if conf.get("fixed_db") else []),
                     IMAGE, "python", "/app/wake.py"])
        self.wait(conf)
        return True

    def wait(self, conf: Mapping[str, Any], tries: int = 30) -> None:
        bind = str(conf["bind"])
        address = ("127.0.0.1" if bind in ("0.0.0.0", "::") else bind, int(conf["port"]))
        for _ in range(tries):
            if self.probe(address):
                return
            self.rt.runner.sleep(1)
        raise TimeoutError("the wake words did not start; see: docker logs " + CONTAINER)

    def down(self) -> None:
        self.rt.run(["docker", "rm", "-f", CONTAINER], check=False)


# ── The dashboard: keep names.json in step when it starts ──────────────────────────────────

async def _refresh(app: Any) -> None:
    import asyncio
    if drop_test_words():
        logger.info("wake words: deleted an old %s (test mode keeps nothing on disk now)", TEST_WORDS_FILE)
    runtime = getattr(app.get("sandbox_backend"), "runtime", None)
    if runtime is None:
        return
    try:
        await asyncio.to_thread(write_names, runtime)
    except Exception as e:
        logger.warning("wake words: could not write %s: %s", NAMES_FILE, e)


def register(app: Any) -> None:
    from gateway.auth.middleware import require_csrf
    forget()
    app.on_startup.append(_refresh)
    app.router.add_post("/api/v2/voice/recording", require_csrf(handle_recording))


# ── Quiet while a voice message is recorded (28 Nov) ───────────────────────────────────────

def set_quiet(agent: str, recording: bool, env: Optional[Mapping[str, str]] = None, now: Optional[float] = None) -> None:
    """Ignore ``agent``'s wake words for a moment: while its person records a voice message to it, and a few
    seconds after. The wake service reads quiet.json before it wakes the speaker."""
    now = time.time() if now is None else now
    folder = state_dir(env)
    path = folder / QUIET_FILE
    try:
        rows = json.loads(path.read_text()).get("agents") or {}
    except (OSError, ValueError, AttributeError):
        rows = {}
    rows = {a: float(t) for a, t in rows.items() if isinstance(t, (int, float)) and float(t) > now}
    rows[agent] = now + (QUIET_WHILE_S if recording else QUIET_AFTER_S)
    tmp = folder / (QUIET_FILE + ".tmp")
    tmp.write_text(json.dumps({"agents": rows}))
    os.chmod(tmp, 0o644)
    os.replace(tmp, path)


async def handle_recording(request: "Any") -> "Any":
    """POST /api/v2/voice/recording {agent, recording}: the Logos app says a voice message to ``agent`` is being
    recorded (repeated every few seconds) or has stopped. Only for an agent this person may use."""
    from aiohttp import web
    from gateway import dashboard_api as d
    try:
        body = await request.json()
    except Exception:
        body = {}
    body = body if isinstance(body, dict) else {}
    name = str(body.get("agent") or "")
    user = d._user(request)
    if name not in await d._visible_agents(request, user["username"]):
        return web.json_response({"error": "not_found"}, status=404)
    if settings() is None:
        return web.json_response({"ok": True, "speaker": False})
    try:
        await asyncio.to_thread(set_quiet, name, bool(body.get("recording")))
    except OSError as e:
        logger.warning("wake words: could not write %s: %s", QUIET_FILE, e)
        return web.json_response({"ok": False}, status=503)
    return web.json_response({"ok": True, "speaker": True})
