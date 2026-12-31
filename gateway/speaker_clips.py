"""The kept recordings of Settings › Speaker › Tests, to listen to (13 Dec).

Three speaker tests keep recordings:

- **the wake word service's** (gateway/wake.py ``keep_clip``; ``clips/`` in its state folder, on disk, 20 at most):
  the 2 s before a wake detection, or a name the second check turned down, with what speech-to-text heard in it;
- **speech-to-text's** (gateway/stt.py ``keep_clip``; in the container's memory, 20 at most): unclear speech, no words
  made of it, while "Keep unclear speech" is on;
- **every command** (gateway/speaker_recordings.py; on disk, 7 days), while "Record every command" is on (31 Dec).

This module lists them (newest first), hands one recording's audio to the page, and deletes one. The first
two stay where they are, under the same limits; listing also fetches recorded commands from speech-to-text to disk. The
audio and the words go only to whoever may see the Tests page (rbac ``voice_tuning``); the log says only that one was
deleted. An id is ``w-<stem>`` (wake) or ``s-<stem>`` (speech-to-text), the stem as both make it (``143005-120``), or
``r-<stem>`` (a recorded command), with the day in front (``20261231-143005-120``).

Every function here blocks: call them with ``asyncio.to_thread``.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

STEM = re.compile(r"\d{6}-\d{3}")


class Unreachable(Exception):
    """Speech-to-text did not answer."""


def _wake_dir(env: Optional[Mapping[str, str]] = None) -> Path:
    from gateway import speaker_tests as st
    return st.wake_clips_dir(env)


def _parse(cid: str) -> Optional[Tuple[str, str]]:
    src, _, stem = str(cid or "").partition("-")
    if src == "r":
        from gateway import speaker_recordings
        return (src, stem) if speaker_recordings.STEM.fullmatch(stem) else None
    if src not in ("w", "s") or not STEM.fullmatch(stem):
        return None
    return src, stem


def _clean(meta: Any) -> Dict[str, Any]:
    return {k: v for k, v in meta.items() if isinstance(v, (int, float, str, bool, type(None)))} if isinstance(meta, dict) else {}


def _row(src: str, stem: str, t: Optional[float], meta: Mapping[str, Any]) -> Dict[str, Any]:
    """One recording as the page shows it: when, how long, what was heard in it, which name and how it was heard."""
    try:
        seconds = round(float(meta.get("seconds")), 1)
    except (TypeError, ValueError):
        seconds = None
    heard = meta.get("heard")
    return {"id": f"{src}-{stem}", "source": {"w": "wake", "s": "stt"}.get(src, "command"), "t": t, "seconds": seconds,
            "heard": str(heard) if heard else None, "phrase": str(meta["phrase"]) if meta.get("phrase") else None,
            "how": str(meta["how"]) if meta.get("how") else None}


def wake_clips(env: Optional[Mapping[str, str]] = None) -> List[Dict[str, Any]]:
    folder = _wake_dir(env)
    try:
        names = [n for n in os.listdir(folder) if n.endswith(".wav") and STEM.fullmatch(n[:-4])]
    except OSError:
        return []
    out = []
    for n in names:
        stem = n[:-4]
        try:
            t = (folder / n).stat().st_mtime
        except OSError:
            continue
        try:
            meta = json.loads((folder / (stem + ".json")).read_text())
        except (OSError, ValueError):
            meta = {}
        out.append(_row("w", stem, t, _clean(meta)))
    return out


def _stt_on(env: Optional[Mapping[str, str]] = None) -> bool:
    try:
        from gateway import stt_host
        return stt_host.settings(os.environ if env is None else env) is not None
    except Exception:
        return False


def _stt(path: str, env: Optional[Mapping[str, str]] = None, method: str = "GET", timeout: float = 4.0) -> bytes:
    import urllib.error
    import urllib.request
    from gateway import stt_host
    req = urllib.request.Request(stt_host.base_url() + path, data=b"{}" if method == "POST" else None, method=method,
                                 headers={"Content-Type": "application/json",
                                          "Authorization": "Bearer " + stt_host.token(os.environ if env is None else env)})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise KeyError(path) from None
        raise Unreachable(str(e.code)) from None
    except (OSError, ValueError) as e:
        raise Unreachable(type(e).__name__) from None


def stt_clips(env: Optional[Mapping[str, str]] = None) -> List[Dict[str, Any]]:
    """Speech-to-text's kept clips. Unreachable when it does not answer."""
    if not _stt_on(env):
        return []
    try:
        got = json.loads(_stt("/clips/list", env) or b"{}")
    except KeyError:
        return []                                # an older container: nothing to list
    except ValueError:
        raise Unreachable("not JSON") from None
    out = []
    for c in (got.get("clips") or []) if isinstance(got, dict) else []:
        meta = _clean(c)
        stem = str(meta.get("id") or "")
        if STEM.fullmatch(stem):
            t = meta.get("t") if isinstance(meta.get("t"), (int, float)) else None
            out.append(_row("s", stem, t, meta))
    return out


def listing(env: Optional[Mapping[str, str]] = None) -> Dict[str, Any]:
    """``{"clips": [...newest first], "problem": ""}``."""
    from gateway import speaker_recordings
    speaker_recordings.collect(env)
    clips, problem = wake_clips(env), ""
    clips += [_row("r", r["stem"], r["t"], _clean(r)) for r in speaker_recordings.rows(env)]
    try:
        clips += stt_clips(env)
    except Unreachable:
        problem = "Speech-to-text did not answer, so its recordings are not listed."
    clips.sort(key=lambda c: c["t"] or 0, reverse=True)
    return {"clips": clips, "problem": problem}


def audio(cid: str, env: Optional[Mapping[str, str]] = None) -> Optional[bytes]:
    """One recording's .wav, or None when there is no such recording. Unreachable from speech-to-text."""
    got = _parse(cid)
    if got is None:
        return None
    src, stem = got
    if src == "r":
        from gateway import speaker_recordings
        return speaker_recordings.audio(stem, env)
    if src == "w":
        try:
            return (_wake_dir(env) / (stem + ".wav")).read_bytes()
        except OSError:
            return None
    if not _stt_on(env):
        return None
    try:
        return _stt(f"/clips/audio?id={stem}", env)
    except KeyError:
        return None


def delete(cid: str, env: Optional[Mapping[str, str]] = None) -> bool:
    """One recording deleted; True when it was there. Unreachable from speech-to-text."""
    got = _parse(cid)
    if got is None:
        return False
    src, stem = got
    if src == "r":
        from gateway import speaker_recordings
        return speaker_recordings.delete(stem, env)
    if src == "w":
        gone = False
        for ext in (".wav", ".json"):
            try:
                (_wake_dir(env) / (stem + ext)).unlink()
                gone = gone or ext == ".wav"
            except OSError:
                pass
        return gone
    if not _stt_on(env):
        return False
    try:
        return int(json.loads(_stt(f"/clips/delete?id={stem}", env, method="POST") or b"{}").get("deleted") or 0) > 0
    except (KeyError, ValueError, AttributeError):
        return False


# ── the routes (gateway/speaker_tests.py registers them, with its own guard) ─────────────────────────

async def get_list(request: Any) -> Any:
    import asyncio
    from aiohttp import web
    return web.json_response(await asyncio.to_thread(listing))


async def get_audio(request: Any) -> Any:
    import asyncio
    from aiohttp import web
    try:
        data = await asyncio.to_thread(audio, request.match_info.get("id", ""))
    except Unreachable:
        return web.json_response({"error": "unreachable", "message": "Speech-to-text did not answer."}, status=502)
    if data is None:
        return web.json_response({"error": "not_found", "message": "That recording is no longer kept."}, status=404)
    return web.Response(body=data, content_type="audio/wav", headers={"Cache-Control": "no-store"})


async def delete_one(request: Any) -> Any:
    import asyncio
    from aiohttp import web
    from gateway import speaker_tests as st
    cid = request.match_info.get("id", "")
    try:
        gone = await asyncio.to_thread(delete, cid)
    except Unreachable:
        return web.json_response({"error": "unreachable", "message": "Speech-to-text did not answer."}, status=502)
    if not gone:
        return web.json_response({"error": "not_found", "message": "That recording is no longer kept."}, status=404)
    st._audit(request, "speaker_test_clip_deleted", clip=cid)
    return web.json_response(await asyncio.to_thread(listing))
