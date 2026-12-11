"""Waking an Echo that Spotify no longer lists (11 Dec; docs/music.md "Waking an Echo").

An idle Echo drops off Spotify's device list and Spotify then refuses to start anything on it. Instead of asking a
person to start a song from the Spotify app, Logos asks Home Assistant to run a spoken-style command on the Echo
(the community Alexa Media Player integration: ``media_player.play_media`` with type ``custom``). The Echo opens
Spotify and shows up in Spotify's list; then what was asked for is started on it, replacing what the Echo began.

Once per play request, never in a loop. Never logged: what was asked for or played; only "wake tried", "woke",
"did not wake". Blocking: call from a thread. Standard library only (plus the gateway's own modules).
"""
from __future__ import annotations

import logging
import re
import time
from typing import Any, Callable, Mapping, NamedTuple, Optional

logger = logging.getLogger(__name__)

#: What the Echo is told to do. It opens Spotify on the Echo, which then appears in Spotify's device list.
WAKE_COMMAND = "play spotify"
WAKE_CONTENT_TYPE = "custom"
WAIT_S = 10.0
POLL_S = 1.0
ENTITY = re.compile(r"^media_player\.[a-z0-9_]+$")

#: ``(method, path, data) -> parsed JSON``; the default talks to Home Assistant.
Ha = Callable[[str, str, Optional[dict]], Any]


class Woke(NamedTuple):
    tried: bool          # the wake command was given to Home Assistant
    device_id: str       # the speaker's id in Spotify's list now; "" when it did not appear


def _default_ha(env: Mapping[str, str]) -> Ha:
    from gateway import speaker_basics as sb
    ha = sb._ha(env)                                     # raises when Home Assistant is not set up
    return lambda method, path, data=None: sb._call(ha, method, path, data)


def entity_for(chosen: Mapping[str, Any], ha: Ha) -> str:
    """The Home Assistant media player of the chosen speaker: the ``wake_entity`` kept beside it, else the
    ``media_player.*`` whose friendly name is the speaker's name. "" when there is none."""
    from gateway import spotify
    kept = str(chosen.get("wake_entity") or "").strip().lower()
    if ENTITY.fullmatch(kept):
        return kept
    name = spotify._plain(chosen.get("name"))
    if not name:
        return ""
    for st in ha("GET", "/api/states", None) or []:
        eid = str((st or {}).get("entity_id") or "")
        if eid.startswith("media_player.") and ENTITY.fullmatch(eid) \
                and spotify._plain(((st.get("attributes") or {}).get("friendly_name"))) == name:
            return eid
    return ""


def wake(env: Mapping[str, str], acc: Any, chosen: Mapping[str, Any], ha: Optional[Ha] = None,
         sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic) -> Woke:
    """Wake the chosen speaker and wait for Spotify to list it. Never raises."""
    from gateway import spotify
    try:
        ha = ha or _default_ha(env)
        entity = entity_for(chosen, ha)
        if not entity:
            return Woke(False, "")
        ha("POST", "/api/services/media_player/play_media",
           {"entity_id": entity, "media_content_type": WAKE_CONTENT_TYPE, "media_content_id": WAKE_COMMAND})
    except Exception as e:
        logger.info("music: did not wake (%s)", type(e).__name__)
        return Woke(False, "")
    logger.info("music: wake tried")
    end = clock() + WAIT_S
    while True:
        try:
            device, seen = spotify.device_for(acc, chosen)
            if seen:
                logger.info("music: woke")
                return Woke(True, device)
        except Exception:
            pass                                          # Spotify busy for a second: look again
        if clock() >= end:
            break
        sleep(POLL_S)
    logger.info("music: did not wake")
    return Woke(True, "")
