"""Whether the speaker's TV is on, read only (16 Dec).

Logos never changes a TV: no mute, no volume, no power. This only reads, so that speech Logos did not handle itself can
be judged against what a TV may have said (gateway/speaker_gate.py: with the TV on, a long stretch of speech is more
likely the TV than a request).

**Which TV.** ``SPEAKER_TVS=<device id>:media_player.living_room_tv, …`` in ~/.config/logos/speaker (as
``SPEAKER_PLAYERS``). With no entry for the speaker, and the house having exactly one speaker (``TIMER_SPEAKERS`` and
``ANNOUNCE_ENTITY``) and Home Assistant showing exactly one ``media_player`` with ``device_class: tv`` to Logos's own
non-admin account, that one. Otherwise there is no TV and it counts as off. The lookup is kept 10 minutes.

**On** is any state but off, standby, unavailable or unknown. The state is kept 5 seconds, and read within
:data:`BUDGET_S`: a slow or unreachable Home Assistant is "off", and the next request tries again.

Only ``GET`` requests are made here, never a service call. Never logged: an entity id, a device id.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import time
import urllib.request
from typing import Any, Dict, Mapping, Optional, Tuple

STATE_TTL_S = 5.0
LOOKUP_TTL_S = 600.0
FAILED_LOOKUP_TTL_S = 30.0
HA_TIMEOUT_S = 1.5
BUDGET_S = 1.0                      # the most a request waits for this
OFF_STATES = ("off", "standby", "unavailable", "unknown", "")
_TV = re.compile(r"media_player\.[a-z0-9_]+")

_cache: Dict[Tuple[str, str], Tuple[float, Any]] = {}


def _env(env: Optional[Mapping[str, str]]) -> Mapping[str, str]:
    return os.environ if env is None else env


def _get(env: Mapping[str, str], path: str) -> Any:
    """One GET to Home Assistant (never anything else). Raises on any failure."""
    from gateway import house_host
    ha = house_host.ha_settings(env)
    req = urllib.request.Request(f"{ha['url']}{path}", method="GET", headers={"Authorization": f"Bearer {ha['token']}"})
    with urllib.request.urlopen(req, timeout=HA_TIMEOUT_S) as r:        # noqa: S310 - fixed LAN address
        return json.loads(r.read() or b"null")


def _memo(key: Tuple[str, str], ttl_for, make, now: float) -> Any:
    hit = _cache.get(key)
    if hit is not None and hit[0] > now:
        return hit[1]
    value = make()
    _cache[key] = (now + ttl_for(value), value)
    return value


def forget() -> None:
    _cache.clear()


def entity_for(device: str, env: Optional[Mapping[str, str]] = None, now: Optional[float] = None) -> str:
    """The TV of the speaker ``device``, "" when there is none."""
    from gateway import speaker_timers, timers_api, tts_host
    env, now = _env(env), time.monotonic() if now is None else now
    try:
        values = tts_host.parse_env((tts_host.config_dir(env) / tts_host.SETTINGS_FILE).read_text())
    except OSError:
        values = {}
    for part in str(values.get("SPEAKER_TVS") or "").split(","):
        dev, _, ent = part.strip().partition(":")
        if dev.strip() == device and _TV.fullmatch(ent.strip()):
            return ent.strip()
    if str(values.get("SPEAKER_TVS") or "").strip():
        return ""                                  # TVs are named for this house: none for this speaker
    if len(speaker_timers.speakers(timers_api.speaker_conf(env))) != 1:
        return ""

    def find() -> str:
        try:
            rows = _get(env, "/api/states") or []
        except Exception:
            return ""
        tvs = [r.get("entity_id") for r in rows if isinstance(r, dict) and str(r.get("entity_id", "")).startswith("media_player.")
               and (r.get("attributes") or {}).get("device_class") == "tv"]
        return tvs[0] if len(tvs) == 1 and _TV.fullmatch(str(tvs[0])) else ""
    return _memo(("tv", ""), lambda v: LOOKUP_TTL_S if v else FAILED_LOOKUP_TTL_S, find, now)


def is_on(device: str, env: Optional[Mapping[str, str]] = None, now: Optional[float] = None) -> bool:
    """Whether that speaker's TV is on. Blocking; never raises; unknown is off."""
    env, now = _env(env), time.monotonic() if now is None else now
    try:
        entity = entity_for(device, env, now)
        if not entity:
            return False

        def read() -> Optional[str]:
            try:
                return str((_get(env, f"/api/states/{entity}") or {}).get("state") or "")
            except Exception:
                return None
        got = _memo(("state", entity), lambda v: STATE_TTL_S if v is not None else 1.0, read, now)
        return got is not None and got.lower() not in OFF_STATES
    except Exception:
        return False


async def is_on_async(device: str, env: Optional[Mapping[str, str]] = None, budget: float = BUDGET_S) -> bool:
    """:func:`is_on` within ``budget`` seconds; a read that is too slow is "off" (it finishes in its thread and is kept
    for the next request)."""
    try:
        return await asyncio.wait_for(asyncio.shield(asyncio.ensure_future(asyncio.to_thread(is_on, device, env))), budget)
    except Exception:
        return False
