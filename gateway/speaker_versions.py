"""Which firmware each house speaker runs, which Logos integration Home Assistant has, and whether a firmware update
is waiting: Settings › Speaker › Versions.

Home Assistant's integration (0.6.0 and later) has one read-only service for it, ``logos.speaker_versions``, called as
``logos.speaker_ring`` is (gateway/speaker_ring.py) with the house speakers' ``assist_satellite`` entities (the same
list the timers use: gateway/speaker_timers.py ``speakers``). It is the only call made to Home Assistant here. Logos
does not install an update: Home Assistant's own update entity does.

    GET /api/v2/voice/speaker-versions[?fresh=1]    admin only (``voice_tuning``, the speaker's household)
        {"state": "ok" | "no_home_assistant" | "old_integration" | "error" | "no_speakers",
         "integration": "0.6.0" | null,
         "speakers": [{"name", "status", "logos_firmware", "version", "update_available", "installing", "latest",
                       "release_url"}]}

A speaker has no name Logos keeps, so it is "Speaker" (one) or "Speaker 1", "Speaker 2", ... in the order of the list.
No entity id goes to the browser. Every field is optional on the Home Assistant side. The answer is kept for
:data:`CACHE_S`; ``fresh=1`` asks again. Never logged: the address, the token, an entity id.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import time
import urllib.error
import urllib.request
from typing import Any, Dict, List, Mapping, Optional, Tuple

logger = logging.getLogger(__name__)

SERVICE = "logos/speaker_versions"
PATH = "/api/v2/voice/speaker-versions"
CALL_TIMEOUT_S = 15.0
CACHE_S = 60.0
RELEASES = "https://github.com/"

OK, NO_HA, OLD, ERROR, NONE = "ok", "no_home_assistant", "old_integration", "error", "no_speakers"

_cache: Dict[Tuple[str, ...], Tuple[float, Dict[str, Any]]] = {}


class NoIntegration(Exception):
    """Home Assistant has no ``logos.speaker_versions`` (the integration is missing or older than 0.6.0)."""


def call(env: Mapping[str, str], entities: List[str]) -> Dict[str, Any]:
    """Home Assistant's ``logos.speaker_versions`` with a response: ``{"integration", "speakers": {entity: {...}}}``.
    Raises house_host.HouseError (no Home Assistant), NoIntegration, or OSError / ValueError on any other failure."""
    from gateway import house_host
    ha = house_host.ha_settings(env)
    req = urllib.request.Request(f"{ha['url']}/api/services/{SERVICE}?return_response",
                                 data=json.dumps({"entity_id": list(entities)}).encode(), method="POST",
                                 headers={"Authorization": f"Bearer {ha['token']}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=CALL_TIMEOUT_S) as r:      # noqa: S310 - fixed LAN address
            out = json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        if e.code in (400, 404):
            raise NoIntegration(f"answer {e.code}")
        raise OSError(f"answer {e.code}")
    got = (out or {}).get("service_response") if isinstance(out, dict) else None
    if not isinstance(got, dict) or not isinstance(got.get("speakers"), dict):
        raise ValueError("no answer per speaker")
    return got


def _text(v: Any) -> Optional[str]:
    return str(v).strip()[:80] or None if isinstance(v, (str, int, float)) and not isinstance(v, bool) else None


def tidy(entities: List[str], got: Mapping[str, Any]) -> Dict[str, Any]:
    """Home Assistant's answer as the page's: one entry per speaker asked about, in order, every field optional."""
    answers = got.get("speakers") or {}
    speakers = []
    for i, ent in enumerate(entities):
        s = answers.get(ent)
        s = s if isinstance(s, dict) else {}
        u = s.get("update")
        u = u if isinstance(u, dict) else {}
        url = u.get("release_url")
        speakers.append({
            "name": "Speaker" if len(entities) == 1 else f"Speaker {i + 1}",
            "status": _text(s.get("status")) or "unavailable",
            "logos_firmware": s.get("logos_firmware") is True,
            "version": _text(s.get("version")) or _text(u.get("installed")),
            "update_available": u.get("available") is True,
            "installing": u.get("installing") is True,
            "latest": _text(u.get("latest")),
            "release_url": url if isinstance(url, str) and url.startswith(RELEASES) and len(url) <= 300 else None,
        })
    return {"state": OK, "integration": _text(got.get("integration")), "speakers": speakers}


def fetch(env: Mapping[str, str], entities: List[str], fresh: bool = False, clock=time.time) -> Dict[str, Any]:
    """The page's answer (blocking). Never raises."""
    from gateway import house_host
    if not entities:
        return {"state": NONE, "integration": None, "speakers": []}
    key = tuple(entities)
    now = clock()
    hit = _cache.get(key)
    if hit and not fresh and now - hit[0] < CACHE_S:
        return hit[1]
    try:
        out = tidy(list(entities), call(env, list(entities)))
    except house_host.HouseError:
        return {"state": NO_HA, "integration": None, "speakers": []}
    except NoIntegration:
        out = {"state": OLD, "integration": None, "speakers": []}
    except Exception as e:
        logger.warning("speaker versions: Home Assistant did not answer (%s)", type(e).__name__)
        return {"state": ERROR, "integration": None, "speakers": []}       # not kept: asked again at the next look
    _cache[key] = (now, out)
    return out


# ── the route ───────────────────────────────────────────────────────────────────────────────

def _entities(env: Mapping[str, str]) -> List[str]:
    from gateway import speaker_timers, timers_api
    return speaker_timers.speakers(timers_api.speaker_conf(env))


async def _get(request: Any) -> Any:
    from aiohttp import web
    svc = request.app.get("timers")
    env = svc.env if svc is not None else os.environ
    fresh = request.query.get("fresh") == "1"
    entities = await asyncio.to_thread(_entities, env)
    out = await asyncio.to_thread(fetch, env, entities, fresh)
    return web.json_response(out)


def register(app: Any) -> None:
    from gateway import speaker_tests
    app.router.add_get(PATH, speaker_tests._guarded(_get))
