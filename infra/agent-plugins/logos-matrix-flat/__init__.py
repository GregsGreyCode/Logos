"""Scheduled messages straight into the Matrix chat, not a "Hermes — <job>" thread each (21 Nov).

The agents' config already asks for this (``platforms.matrix.extra.cron_continuable_surface:
in_channel``, #134), but hermes honours it only for an adapter whose class says
``supports_inchannel_continuable = True``; Slack's does, Matrix's does not yet, so hermes quietly fell
back to a thread for every briefing and daily question. This marks the Matrix adapter class. hermes then
posts the message flat and seeds (or, for a briefing, mirrors into) the chat's session, so the agent
still sees what it sent when its person answers.

No "home channel" prompt either (12 Dec, a clean install: the household agent's first message in a new chat was
hermes' "📬 No home channel is set for Matrix… Type /sethome…"). Where scheduled messages go is Logos's to set
(``matrix.home_room``, MATRIX_HOME_ROOM), never a person's: the prompt is dropped and logged
(:func:`quiet_home_prompt` wraps the gateway's ``_deliver_platform_notice``; every other notice goes out as before).
"""
from __future__ import annotations

import logging
import sys
import threading
import time

logger = logging.getLogger("logos.matrix_flat")
ADAPTER_MODULE_SUFFIX = "platforms__matrix.adapter"


def _find_adapter_class():
    for name, mod in list(sys.modules.items()):
        if name.endswith(ADAPTER_MODULE_SUFFIX) and hasattr(mod, "MatrixAdapter"):
            return mod.MatrixAdapter
    return None


def mark(cls) -> None:
    cls.supports_inchannel_continuable = True
    logger.info("Matrix: scheduled messages go straight into the chat")


def _mark_when_loaded(timeout: float = 600.0) -> None:
    end = time.time() + timeout
    while time.time() < end:
        cls = _find_adapter_class()
        if cls is not None:
            mark(cls)
            return
        time.sleep(0.2)
    logger.error("Matrix: the adapter never loaded; scheduled messages will open threads")


def is_home_prompt(source, content) -> bool:
    """hermes' one-time "no home channel" prompt to a Matrix chat (any language: it starts with 📬 and names /sethome)."""
    platform = getattr(getattr(source, "platform", None), "value", getattr(source, "platform", None))
    text = str(content or "")
    return str(platform or "").lower() == "matrix" and text.startswith("📬") and "/sethome" in text


def quiet_home_prompt(cls) -> bool:
    """Wrap ``cls._deliver_platform_notice`` (hermes' GatewayNotificationsMixin) so the home-channel prompt is not
    sent. True when wrapped (now or before)."""
    original = getattr(cls, "_deliver_platform_notice", None)
    if original is None:
        return False
    if getattr(original, "_logos_quiet", False):
        return True

    async def _deliver_platform_notice(self, source, content, *a, **k):
        if is_home_prompt(source, content):
            logger.info("Matrix: the home channel prompt was not sent (Logos sets where scheduled messages go)")
            return None
        return await original(self, source, content, *a, **k)
    _deliver_platform_notice._logos_quiet = True
    cls._deliver_platform_notice = _deliver_platform_notice
    return True


def _notices_class():
    try:
        from gateway.run_notifications import GatewayNotificationsMixin   # hermes' gateway, inside the agent
    except Exception:
        return None
    return GatewayNotificationsMixin


def register(ctx):
    cls = _find_adapter_class()
    if cls is not None:
        mark(cls)
    else:
        threading.Thread(target=_mark_when_loaded, daemon=True, name="logos-matrix-flat").start()
    notices = _notices_class()
    if notices is None or not quiet_home_prompt(notices):
        logger.warning("Matrix: the home channel prompt could not be quietened")
