"""A reply to another message waits its turn instead of steering the answer in progress (Greg, 2 Dec).

With ``busy_input_mode: steer`` (agents/<name>.yaml) a message sent while the agent is answering joins that run
after its next step: right for a correction ("Quote*"), wrong for a reply to a different message. Greg answered the
daily question at length, then replied "na all good, it's today" to a parcel-delivery question the agent had also
asked; that reply was folded into the run thinking about the first answer, where it made no sense.

So: in steer mode, a message that replies to (quotes) a message other than the one the running turn replied to, or
than the running turn's own message, is queued as its own turn. A plain follow-up (no quote) still steers.
"""
from __future__ import annotations

import logging
import sys
import threading
import time

logger = logging.getLogger("logos.steer_guard")
MIXIN_MODULE = "gateway.run_busy"
MIXIN = "GatewayBusySessionMixin"


def about_something_else(event, running) -> bool:
    """True when `event` quotes a message that the running turn is not about."""
    quoted = getattr(event, "reply_to_message_id", None)
    if not quoted:
        return False
    if running is None:
        return False
    return quoted not in {getattr(running, "reply_to_message_id", None), getattr(running, "message_id", None)}


def patch(cls) -> None:
    if getattr(cls, "_logos_steer_guard", False):
        return
    original = cls._resolve_busy_steer_or_redirect

    async def resolve(self, event, session_key, effective_mode, running_agent):
        if effective_mode == "steer":
            try:
                state = self._peek_session_state(session_key)
                running = state.turn.running_event() if state else None
                if about_something_else(event, running):
                    logger.info("A reply to another message waits its turn (session %s)", session_key)
                    effective_mode = "queue"
            except Exception as err:            # never lose the message over this
                logger.debug("steer guard: %s", err)
        return await original(self, event, session_key, effective_mode, running_agent)

    cls._resolve_busy_steer_or_redirect = resolve
    cls._logos_steer_guard = True
    logger.info("Busy steer: a reply to another message waits its turn")


def _find():
    mod = sys.modules.get(MIXIN_MODULE)
    return getattr(mod, MIXIN, None) if mod else None


def _patch_when_loaded(timeout: float = 600.0) -> None:
    end = time.time() + timeout
    while time.time() < end:
        cls = _find()
        if cls is not None and hasattr(cls, "_resolve_busy_steer_or_redirect"):
            patch(cls)
            return
        time.sleep(0.2)
    logger.info("steer guard: the gateway never loaded (not a gateway process)")


def register(ctx):
    cls = _find()
    if cls is not None and hasattr(cls, "_resolve_busy_steer_or_redirect"):
        patch(cls)
    else:
        threading.Thread(target=_patch_when_loaded, daemon=True, name="logos-steer-guard").start()
