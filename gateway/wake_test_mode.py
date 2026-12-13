"""Wake word test mode from Settings › Speaker › Tests (13 Dec): switched on and off, and what it heard, on the page.

Test mode itself is the wake word service's (gateway/wake.py ``Utterances``): while ``test.json`` in its state folder
has an ``until`` still ahead, no name wakes anything and each stretch of sound (how long, how loud, the words
speech-to-text heard in it, which spotter heard which name) is kept in the container's memory, the last 200 at most.
This module only:

- **writes** ``test.json`` (``{"until": now + 30 min}``, owner-only; a ``gain`` or ``fixed`` set there by hand is
  kept) and switches it off early (``until`` 0, or the file removed when nothing else is in it);
- **reads** the rows through the container's own listener on 127.0.0.1 (``docker exec logos-wake python
  /app/wake.py --test-log``), on each request, and hands them to the page. No port is published, nothing is kept here
  and nothing is written to disk or to the log: the words heard go only to whoever may see the Tests page (rbac
  ``voice_tuning``), and the dashboard's log says only that test mode was switched on or off.

Every function here blocks (files, ``docker``): call them with ``asyncio.to_thread``.
"""
from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional

TEST_FILE = "test.json"                  # gateway/wake.py TEST_FILE
MINUTES = 30                             # how long the page's button switches it on for
READ_TIMEOUT_S = 8.0
PATH = "/api/v2/speaker/tests/test-mode"
UNREACHABLE = "The wake word service did not answer, so what it heard cannot be shown."
NOT_SET_UP = "The speaker's wake words are not set up."


class ReadError(Exception):
    """The rows could not be read (the container is not running, or did not answer)."""


def _env(env: Optional[Mapping[str, str]]) -> Mapping[str, str]:
    return os.environ if env is None else env


def _state(env: Optional[Mapping[str, str]] = None) -> Path:
    from gateway import wake_host
    return wake_host.state_dir(_env(env))


def wake_set_up(env: Optional[Mapping[str, str]] = None) -> bool:
    """The wake words are on here (``WAKE_PORT`` in the speaker file)."""
    from gateway import wake_host
    try:
        return wake_host.settings(_env(env)) is not None
    except Exception:
        return False


def speaker_set_up(env: Optional[Mapping[str, str]] = None) -> bool:
    """A house speaker is set up: its voices or its wake words (the speaker file)."""
    if wake_set_up(env):
        return True
    try:
        from gateway import tts_host
        return tts_host.settings(_env(env)) is not None
    except Exception:
        return False


def _read(env: Optional[Mapping[str, str]] = None) -> Dict[str, Any]:
    try:
        data = json.loads((_state(env) / TEST_FILE).read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def until(env: Optional[Mapping[str, str]] = None, now: Optional[float] = None) -> float:
    """When test mode ends (epoch s), or 0 when it is off: the same reading as gateway/wake.py ``test_mode``."""
    now = time.time() if now is None else now
    try:
        u = float(_read(env).get("until", 0))
    except (TypeError, ValueError):
        return 0.0
    return u if u > now else 0.0


def switch(on: bool, env: Optional[Mapping[str, str]] = None, now: Optional[float] = None) -> float:
    """Test mode on for :data:`MINUTES` from now, or off. Returns its new ``until`` (0: off). KeyError when the wake
    words are not set up here (no state folder to write in)."""
    now = time.time() if now is None else now
    folder = _state(env)
    if not wake_set_up(env) or not folder.is_dir():
        raise KeyError("wake words not set up")
    path = folder / TEST_FILE
    data = {k: v for k, v in _read(env).items() if k != "until"}      # a gain or fixed set by hand stays
    if not on and not data:
        try:
            path.unlink()
        except FileNotFoundError:
            pass
        return 0.0
    new = round(now + MINUTES * 60) if on else 0
    tmp = folder / (TEST_FILE + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({**data, "until": new}, f)
    os.replace(tmp, path)
    return float(new)


def _docker_read() -> str:
    from gateway import wake_host
    try:
        p = subprocess.run(["docker", "exec", wake_host.CONTAINER, "python", "/app/wake.py", "--test-log"],
                           capture_output=True, text=True, timeout=READ_TIMEOUT_S)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise ReadError(type(e).__name__) from None
    if p.returncode != 0:
        raise ReadError(f"exit {p.returncode}")       # never its output: it could hold words heard
    return p.stdout


def read_rows(reader: Optional[Callable[[], str]] = None) -> List[Dict[str, Any]]:
    """Test mode's rows from the container's memory, oldest first. ReadError when it cannot be reached."""
    out = (reader or _docker_read)()
    rows = []
    for line in out.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue                              # "(nothing: test mode is off, or nothing was heard yet)"
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            rows.append(row)
    return rows


def _phrases(env: Optional[Mapping[str, str]] = None) -> Dict[str, str]:
    """Phrase id -> the phrase ("hey_juno" -> "Hey Juno"), from names.json."""
    from gateway import wake_host
    try:
        data = json.loads((_state(env) / wake_host.NAMES_FILE).read_text())
        return {wake_host._id(p["phrase"]): str(p["phrase"]) for p in data.get("phrases", []) if p.get("phrase")}
    except (OSError, ValueError, AttributeError, TypeError, KeyError):
        return {}


def _num(v: Any) -> Optional[float]:
    try:
        return round(float(v), 1)
    except (TypeError, ValueError):
        return None


def shape(row: Mapping[str, Any], names: Mapping[str, str]) -> Dict[str, Any]:
    """One row as the page shows it: names as people say them, which spotter, what would have woken."""
    say = lambda ids: [names.get(str(i), str(i)) for i in (ids or []) if i]          # noqa: E731
    wake = row.get("wake")
    first = [str(i) for i in (row.get("first") or [])]
    return {"t": row.get("t") if isinstance(row.get("t"), (int, float)) else None, "at": str(row.get("at") or ""),
            "s": _num(row.get("s")), "loud": _num(row.get("loud")), "room": _num(row.get("room")),
            "heard": str(row["heard"]) if row.get("heard") else None,
            "spotter": say(first), "second": say(row.get("willing")),
            "wake": names.get(str(wake), str(wake)) if wake else None,
            "wake_by": ("spotter" if str(wake) in first else "second") if wake else None}


def state(env: Optional[Mapping[str, str]] = None, now: Optional[float] = None, rows: bool = True,
          reader: Optional[Callable[[], str]] = None) -> Dict[str, Any]:
    """What the page shows: set up or not, on until when, the rows (newest first) and a problem reading them."""
    from gateway import speaker_tests as st
    now = time.time() if now is None else now
    switches = [s for s in st.SWITCHES if s.kind in ("switch", "timed")]
    out: Dict[str, Any] = {"speaker": speaker_set_up(env), "set_up": wake_set_up(env), "on": False, "until": 0.0,
                           "minutes": MINUTES, "rows": [], "problem": "",
                           "switches_on": sum(1 for s in switches if st.on(s.id, env, now)), "switches": len(switches)}
    if not out["set_up"]:
        return out
    u = until(env, now)
    out.update(on=bool(u), until=u)
    if u and rows:
        try:
            names = _phrases(env)
            out["rows"] = [shape(r, names) for r in reversed(read_rows(reader))]
        except ReadError:
            out["problem"] = UNREACHABLE
    return out


# ── the routes (gateway/speaker_tests.py registers them, with its own guard) ─────────────────────────

async def get(request: Any) -> Any:
    import asyncio
    from aiohttp import web
    rows = request.query.get("rows", "1") != "0"
    return web.json_response(await asyncio.to_thread(state, None, None, rows))


async def post(request: Any) -> Any:
    import asyncio
    from aiohttp import web
    from gateway import speaker_tests as st
    try:
        body = await request.json()
        value = body["on"]
    except (ValueError, KeyError, TypeError):
        return web.json_response({"error": "bad_request"}, status=400)
    if not isinstance(value, bool):
        return web.json_response({"error": "bad_request"}, status=400)
    try:
        await asyncio.to_thread(switch, value)
    except KeyError:
        return web.json_response({"error": "not_set_up", "message": NOT_SET_UP}, status=409)
    except OSError as e:
        return web.json_response({"error": "failed", "message": "That did not change just now.",
                                  "detail": type(e).__name__}, status=502)
    st._audit(request, "speaker_test_mode", on=value)        # on or off only: never a word heard
    return web.json_response(await asyncio.to_thread(state, None, None, True))
