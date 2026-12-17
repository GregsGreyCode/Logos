"""Run the house speaker's speech-to-text container (Voice VO.1): the words, and who said them.

The server is :mod:`gateway.stt`; its image (infra/stt/Dockerfile) carries Parakeet TDT 0.6B v3 (English and French),
the CAM++ voice model and the reference voices. It has two doors:

- **Wyoming, on the LAN** (Home Assistant runs on another machine), at the address of the speaker
  voices (``TTS_BIND``) and ``STT_PORT``, in ``~/.config/logos/speaker``::

      TTS_BIND=192.0.2.20      # this machine's LAN address
      STT_PORT=10300           # switches Logos speech-to-text on (Wyoming's usual port)
      STT_TRIM=0               # optional: keep what follows a request (a TV); dropped by default (gateway/stt.py)
      STT_END=1                # optional: a whole request Logos does itself ends the listening (off by default;
                               # needs the Logos integration's speech to text in Home Assistant, docs/speaker.md)
      STT_LISTEN_MAX_S=10      # optional: stop listening after this many seconds (3 to 14; off by default)

  No ``STT_PORT``: off, and Home Assistant keeps its own Whisper.
- **HTTP for the dashboard, on 127.0.0.1 only** (port 8101), with a token made here
  (``~/.config/logos/stt.token``, 0600): the agents' sandboxes cannot reach it, and the LAN port
  has no token behind it.

It starts on the ``up`` of an agent whose definition has ``speaker_voice:`` (the Household agent),
with the speaker voices.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import socket
from pathlib import Path
from typing import Any, Callable, Dict, Mapping, Optional

from gateway import tts_host

CONTAINER = "logos-stt"
IMAGE = "logos-stt:3"                   # 3: the Parakeet encoder at a fixed Hugging Face revision (2: Parakeet v3)
WYOMING_PORT = 10300
HTTP_PORT = 8101
RUN_AS = "10000:10000"
MEMORY = "2g"                     # Parakeet v3 and CAM++ use about 900-950 MB loaded; a ceiling, not a reservation
TOKEN_FILE = "stt.token"
FILES = [Path(__file__).with_name("stt.py"), Path(__file__).with_name("voiceprint.py"),
         Path(__file__).with_name("household_words.py"), Path(__file__).with_name("stt_tail.py"), Path(__file__).with_name("common-words.txt.gz")]
BUILD_DIR = Path(__file__).resolve().parent.parent / "infra" / "stt"


class SttError(Exception):
    pass


def settings(env: Optional[Mapping[str, str]] = None) -> Optional[Dict[str, Any]]:
    """``{"bind", "port", "trim", "end", "limit"}`` when Logos speech-to-text is switched on, else None. ``trim``:
    what follows a request is dropped before the words are made (on unless ``STT_TRIM=0``). ``end``: a whole request
    ends the turn (off unless ``STT_END=1``). ``limit``: seconds of listening at most (``STT_LISTEN_MAX_S``, 3 to
    14; 0: Home Assistant's own limit)."""
    env = os.environ if env is None else env
    conf = tts_host.settings(env)              # TTS_BIND, checked there
    if conf is None:
        return None
    try:
        values = tts_host.parse_env((tts_host.config_dir(env) / tts_host.SETTINGS_FILE).read_text())
    except OSError:
        return None
    raw = values.get("STT_PORT", "")
    if not raw:
        return None
    try:
        port = int(raw)
    except ValueError:
        port = 0
    if not 1 <= port <= 65535 or port == conf["port"]:
        raise SttError(f"{tts_host.config_dir(env) / tts_host.SETTINGS_FILE}: STT_PORT must be a port number, "
                       "not the speaker voices' port")
    try:
        limit = float(values.get("STT_LISTEN_MAX_S", "").strip() or 0)
    except ValueError:
        limit = 0.0
    # 7 Dec: not in the file: None, and the speaker test's switch decides (Settings › Speaker › Tests; on for trim,
    # off for end), sent with the household words (send_words).
    trim, end = values.get("STT_TRIM", "").strip(), values.get("STT_END", "").strip()
    return {"bind": conf["bind"], "port": port, "trim": None if trim == "" else trim != "0",
            "end": None if end == "" else end == "1", "limit": limit if 3.0 <= limit <= 14.0 else 0.0}


def token(env: Optional[Mapping[str, str]] = None) -> str:
    """The dashboard's key to the HTTP door: made once, owner-only."""
    env = os.environ if env is None else env
    path = tts_host.config_dir(env) / TOKEN_FILE
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            pass
        else:
            with os.fdopen(fd, "w") as f:
                f.write(secrets.token_urlsafe(32) + "\n")
    return path.read_text().strip()


def fill_key(env: Optional[Mapping[str, str]] = None) -> str:
    """The key the wake word service sends the audio around a wake with (8 Dec, gap-free start; gateway/stt.py
    ``Fills``): made from the dashboard's token, so it needs no file of its own, and is not that token (the wake
    container faces the LAN). gateway/wake_host.py gives it to that container."""
    return hmac.new(token(env).encode(), b"logos-wake-fill", hashlib.sha256).hexdigest()[:32]


def base_url() -> str:
    return f"http://127.0.0.1:{HTTP_PORT}"


def send_words(entries: Any, env: Optional[Mapping[str, str]] = None, timeout: float = 5.0, names: Any = ()) -> int:
    """Settings › Household words to the container (``POST /words``, the HTTP door), with the names known
    automatically. Blocking; how many words it now has. Raises OSError when it does not answer."""
    import urllib.request
    body: Dict[str, Any] = {"words": list(entries), "names": list(names)}
    try:                                         # the speaker tests' switches for the container (7 Dec)
        from gateway import speaker_tests
        body["tests"] = speaker_tests.for_stt(env)
    except Exception:
        pass
    req = urllib.request.Request(base_url() + "/words", data=json.dumps(body).encode(),
                                 method="POST", headers={"Content-Type": "application/json",
                                                         "Authorization": "Bearer " + token(env)})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return int((json.loads(r.read() or b"{}") or {}).get("words") or 0)


def send_tv(on: bool, env: Optional[Mapping[str, str]] = None, timeout: float = 2.0) -> bool:
    """Whether the speaker's TV is on, to the container (``POST /tv``; gateway/speaker_tv.py). Blocking; what the container
    now holds. Raises OSError when it does not answer (an older container answers 404: the same)."""
    import urllib.request
    req = urllib.request.Request(base_url() + "/tv", data=json.dumps({"on": bool(on)}).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "Authorization": "Bearer " + token(env)})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return bool((json.loads(r.read() or b"{}") or {}).get("on"))


def clips(env: Optional[Mapping[str, str]] = None, delete: bool = False, timeout: float = 3.0) -> int:
    """The unclear speech the container keeps while the speaker test is on (7 Dec): how many clips; with ``delete``,
    deleted first and how many were. Blocking; raises OSError when it does not answer."""
    import urllib.request
    req = urllib.request.Request(base_url() + ("/clips/delete" if delete else "/clips"),
                                 data=b"{}" if delete else None, method="POST" if delete else "GET",
                                 headers={"Content-Type": "application/json", "Authorization": "Bearer " + token(env)})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        got = json.loads(r.read() or b"{}") or {}
    return int(got.get("deleted" if delete else "count") or 0)


def can_connect(address: tuple, timeout: float = 2.0) -> bool:
    try:
        with socket.create_connection(address, timeout=timeout):
            return True
    except OSError:
        return False


class SttHost:
    def __init__(self, runtime: Any, env: Optional[Mapping[str, str]] = None,
                 probe: Callable[[tuple], bool] = can_connect):
        self.rt, self.env, self.probe = runtime, (os.environ if env is None else env), probe

    def running(self) -> bool:
        out = self.rt.run(["docker", "ps", "--filter", f"name=^{CONTAINER}$", "--format", "{{.Names}}"], check=False)
        return CONTAINER in out.split()

    def _label(self) -> str:
        return self.rt.run(["docker", "inspect", CONTAINER, "-f", '{{index .Config.Labels "logos.stt.stamp"}}'],
                           check=False).strip()

    def ensure_image(self) -> bool:
        if self.rt.runner.run(["docker", "image", "inspect", IMAGE]).returncode == 0:
            return False
        self.rt.run(["docker", "build", "-q", "-t", IMAGE, str(BUILD_DIR)])
        return True

    def up(self) -> Optional[bool]:
        """None when off (no ``STT_PORT``), True when (re)started, False when already as it should be."""
        conf = settings(self.env)
        if conf is None:
            return None
        key = token(self.env)
        stamp = hashlib.sha256((json.dumps(conf, sort_keys=True) + key + (BUILD_DIR / "Dockerfile").read_text()).encode()
                               + b"".join(f.read_bytes() for f in FILES)).hexdigest()[:16]
        if self.running() and self._label() == stamp:
            return False
        self.ensure_image()
        self.rt.run(["docker", "rm", "-f", CONTAINER], check=False)
        mounts = [a for f in FILES for a in ("-v", f"{f}:/app/{f.name}:ro")]
        self.rt.run(["docker", "run", "-d", "--name", CONTAINER, "--restart", "unless-stopped",
                     "--label", f"logos.stt.stamp={stamp}", "--user", RUN_AS,
                     "--memory", MEMORY, "--read-only", "--tmpfs", "/tmp",
                     "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
                     "--dns", "127.0.0.1",          # it never calls out (and onnxruntime's telemetry cannot)
                     "-p", f"{conf['bind']}:{conf['port']}:{WYOMING_PORT}",
                     "-p", f"127.0.0.1:{HTTP_PORT}:{HTTP_PORT}",
                     *mounts, "-e", f"STT_TOKEN={key}", "-e", "HOME=/tmp",
                     "-e", f"STT_FILL_KEY={fill_key(self.env)}",     # 8 Dec: the wake service's audio (gap-free start)
                     *(["-e", f"STT_TRIM={1 if conf['trim'] else 0}"] if conf["trim"] is not None else []),
                     *(["-e", f"STT_END={1 if conf['end'] else 0}"] if conf["end"] is not None else []),
                     "-e", f"STT_LISTEN_MAX_S={conf['limit']:g}",
                     IMAGE, "python", "/app/stt.py"])
        self.wait(conf)
        return True

    def wait(self, conf: Mapping[str, Any], tries: int = 60) -> None:
        for _ in range(tries):
            if self.probe(tts_host.client_address(conf)):
                return
            self.rt.runner.sleep(1)
        raise TimeoutError("speech to text did not start; see: docker logs " + CONTAINER)

    def down(self) -> None:
        self.rt.run(["docker", "rm", "-f", CONTAINER], check=False)
