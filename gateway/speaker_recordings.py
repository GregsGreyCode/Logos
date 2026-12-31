"""Every command said to the house speaker, recorded for two hours at a time (speaker test ``record_commands``, 31 Dec).

To compare ways of telling one voice from another (someone else talking, or a TV, over a command) on the real speaker
in the real room, and not on made-up sound. Off unless someone turns it on in Settings › Speaker › Tests; it ends by
itself (gateway/speaker_tests.py ``CAPTURE_S``).

- **What.** The whole audio of each command as speech-to-text got it, before anything is dropped, with the wake word
  service's audio (the name) in front when there was some; the words made of it; what was measured in it. A false wake
  is recorded too: speech-to-text cannot tell.
- **The way here.** Speech-to-text (gateway/stt.py ``keep_recording``) faces the LAN and writes nothing to disk: it holds
  a recording in memory for ten minutes at most, and the dashboard fetches it from there (:func:`collect`: every minute,
  and when the page asks), after which the container has it no more.
- **Where, and for how long.** ``~/.local/state/logos/speaker-recordings/`` (folder 0700, files 0600), a ``.wav`` and a
  ``.json`` each. :data:`KEEP_S` at most, :data:`KEEP_MAX` at most (the oldest go first), or until deleted on the page.
  They outlive the two hours on purpose: they are for comparing afterwards.
- **Who.** Listened to and deleted by whoever may see the Tests page (gateway/speaker_clips.py, ``voice_tuning``).

Never logged: a word, a sound. Every function blocks and none raises, except :func:`audio`'s and :func:`delete`'s None
and False for what is not there.
"""
from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

logger = logging.getLogger(__name__)

TEST = "record_commands"
FOLDER = "speaker-recordings"
KEEP_S = 7 * 86400
KEEP_MAX = 200                                   # about 100 MB of 15 s commands
STEM = re.compile(r"\d{8}-\d{6}-\d{3}")          # the day in front of speech-to-text's own id
_STT_STEM = re.compile(r"\d{6}-\d{3}")
_lock = threading.Lock()


def folder(env: Optional[Mapping[str, str]] = None) -> Path:
    from gateway import wake_host
    return wake_host.state_dir(env).parent / FOLDER


def _stems(d: Path) -> List[str]:
    try:
        return sorted(n[:-4] for n in os.listdir(d) if n.endswith(".wav") and STEM.fullmatch(n[:-4]))
    except OSError:
        return []


def _leftovers(d: Path, every: bool = False) -> None:
    """What an interrupted write left: a .tmp, or the words (.json) with no sound beside them. ``every``: all there is."""
    try:
        names = set(os.listdir(d))
    except OSError:
        return
    for n in names:
        if every or n.endswith(".tmp") or (n.endswith(".json") and n[:-5] + ".wav" not in names):
            try:
                (d / n).unlink()
            except OSError:
                pass


def _write(path: Path, data: bytes) -> None:
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


def _remove(d: Path, stem: str) -> bool:
    gone = False
    for ext in (".wav", ".json"):
        try:
            (d / (stem + ext)).unlink()
            gone = gone or ext == ".wav"
        except OSError:
            pass
    return gone


def prune(env: Optional[Mapping[str, str]] = None, now: Optional[float] = None) -> int:
    """The recordings past their time, and the oldest over the most kept, deleted; how many were."""
    now, d, gone, left = time.time() if now is None else now, folder(env), 0, []
    _leftovers(d)                                # under _lock (collect): no write is under way
    for stem in _stems(d):
        try:
            t = (d / (stem + ".wav")).stat().st_mtime
        except OSError:
            continue
        if now - t > KEEP_S:
            gone += _remove(d, stem)
        else:
            left.append((t, stem))
    for _, stem in sorted(left)[:-KEEP_MAX]:
        gone += _remove(d, stem)
    return gone


def collect(env: Optional[Mapping[str, str]] = None, now: Optional[float] = None) -> int:
    """What speech-to-text holds, moved here: written first, then deleted there. How many. Never raises."""
    from gateway import speaker_clips
    got = 0
    with _lock:
        try:
            prune(env, now)
            if not speaker_clips._stt_on(env):
                return 0
            rows = json.loads(speaker_clips._stt("/recordings/list", env) or b"{}").get("clips") or []
            d = folder(env)
            for r in rows:
                sid, t = str(r.get("id") or ""), r.get("t")
                if not _STT_STEM.fullmatch(sid) or not isinstance(t, (int, float)):
                    continue
                try:
                    wav = speaker_clips._stt(f"/recordings/audio?id={sid}", env, timeout=10.0)
                except KeyError:
                    continue                     # gone meanwhile
                d.mkdir(mode=0o700, parents=True, exist_ok=True)
                stem = time.strftime("%Y%m%d-", time.localtime(t)) + sid
                meta = {k: v for k, v in r.items() if k != "id" and isinstance(v, (int, float, str, bool, type(None)))}
                _write(d / (stem + ".json"), json.dumps(meta, ensure_ascii=False).encode())
                _write(d / (stem + ".wav"), wav)
                os.utime(d / (stem + ".wav"), (t, t))
                got += 1
                speaker_clips._stt(f"/recordings/delete?id={sid}", env, method="POST")
            if got:
                prune(env, now)
        except KeyError:
            pass                                 # an older container: it records nothing
        except Exception as e:
            logger.info("speaker recordings: not fetched (%s)", type(e).__name__)
    return got


def rows(env: Optional[Mapping[str, str]] = None) -> List[Dict[str, Any]]:
    """``{"stem", "t", **what was measured}`` each, oldest first."""
    d, out = folder(env), []
    for stem in _stems(d):
        try:
            t = (d / (stem + ".wav")).stat().st_mtime
        except OSError:
            continue
        try:
            meta = json.loads((d / (stem + ".json")).read_text())
        except (OSError, ValueError):
            meta = {}
        out.append({**(meta if isinstance(meta, dict) else {}), "stem": stem, "t": t})
    return out


def count(env: Optional[Mapping[str, str]] = None) -> int:
    return len(_stems(folder(env)))


def audio(stem: str, env: Optional[Mapping[str, str]] = None) -> Optional[bytes]:
    if not STEM.fullmatch(stem or ""):
        return None
    try:
        return (folder(env) / (stem + ".wav")).read_bytes()
    except OSError:
        return None


def delete(stem: str, env: Optional[Mapping[str, str]] = None) -> bool:
    return bool(STEM.fullmatch(stem or "")) and _remove(folder(env), stem)


def delete_all(env: Optional[Mapping[str, str]] = None) -> Tuple[int, bool]:
    """Every recording deleted, here and what speech-to-text still holds: how many were, and False when speech-to-text
    did not answer (a command of the last minutes could then still come from it)."""
    from gateway import speaker_clips
    with _lock:
        d = folder(env)
        gone, reached = sum(_remove(d, s) for s in _stems(d)), True
        _leftovers(d, every=True)
        try:
            if speaker_clips._stt_on(env):
                gone += int(json.loads(speaker_clips._stt("/recordings/delete", env, method="POST") or b"{}").get("deleted") or 0)
        except KeyError:
            pass
        except Exception as e:
            logger.info("speaker recordings: speech-to-text's own were not deleted (%s)", type(e).__name__)
            reached = False
    return gone, reached
