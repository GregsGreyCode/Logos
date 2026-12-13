"""A phone alert when the model PC's watcher goes quiet (11 Dec).

The watcher on the model PC (infra/gpu-pc, gateway/model_pc.py) is what pauses the model when a game starts. It
stopped reporting for five hours once and nobody knew, so a game ran with the model still loaded. Every
``CHECK_SECONDS`` this looks at when the watcher last called (``model_pc.view``'s ``seen_at``):

* silent for more than ``SILENT_AFTER`` after having reported before, while the model server still answers: one phone
  alert to whoever manages Logos (kind ``model_pc``, Alert unless they made it Quiet), once per silence;
* it reports again after an alerted silence: one "reporting again" alert;
* a PC that never reported, or no PC linked: nothing. A PC that is switched off: nothing either (the model guard
  says the model server is off too, so the watcher being quiet is no news). When the guard cannot be asked, nothing
  is said and the next look tries again.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

CHECK_SECONDS = 60
SILENT_AFTER = 300                         # seconds without a call from the watcher before it is told
GROUP = "model_pc"                         # notify_prefs.GROUPS
LOST = "The model PC's watcher has stopped reporting. Games will not pause the model until it runs again."
BACK = "The model PC's watcher is reporting again."


def decide(told: bool, seen_at: Optional[float], server_off: Optional[bool], now: float) -> Tuple[Optional[str], bool]:
    """(what to say: "lost", "back" or None, whether a silence is now told). ``server_off``: the model guard's word
    (None: not known)."""
    if not seen_at:
        return None, told                  # never reported (or not linked): nothing to lose
    if now - float(seen_at) <= SILENT_AFTER:
        return ("back", False) if told else (None, False)
    if told or server_off is not False:    # already told, the PC is off, or not known: say nothing
        return None, told
    return "lost", True


def _path(app: Any) -> Optional[Path]:
    store = app.get("push_store")
    return Path(store.folder) / "model-pc-watch.json" if store is not None else None


def _told(path: Optional[Path]) -> bool:
    try:
        return bool(json.loads(path.read_text()).get("told")) if path and path.exists() else False
    except (OSError, ValueError, AttributeError):
        return False


def _keep(path: Optional[Path], told: bool) -> None:
    if not path:
        return
    try:
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"told": told}))
        tmp.replace(path)
    except OSError:
        logger.warning("model PC watch: could not keep the state")


def admin_usernames() -> List[str]:
    """Everyone who manages the models (rbac ``models``), by login name."""
    try:
        from gateway.auth import db as auth_db, rbac
        rows, _ = auth_db.list_users(limit=50, role="admin", status="active")
    except Exception:
        return []
    return [str(r.get("username")) for r in rows if r and r.get("username") and rbac.is_admin(r, "models")]


async def _server_off(app: Any) -> Optional[bool]:
    from gateway import agent_chat, metrics
    runtime = agent_chat.runtime_of(app.get("sandbox_backend"))
    if runtime is None:
        return None
    health = await metrics.guard_health(runtime)
    return None if health is None else bool(health.get("off"))


async def check_once(app: Any, now: Optional[float] = None) -> int:
    """One look; returns how many phone alerts were sent."""
    from gateway import model_pc, push
    now = now or time.time()
    view = await asyncio.to_thread(model_pc.view, app.get("model_pc_path"), now)
    path = _path(app)
    told = _told(path)
    seen_at = view.get("seen_at") if view.get("linked") else None
    quiet = bool(seen_at) and now - float(seen_at) > SILENT_AFTER
    off = await _server_off(app) if quiet and not told else None
    say, now_told = decide(told, seen_at, off, now)
    sent = 0
    if say:
        text = LOST if say == "lost" else BACK
        for username in await asyncio.to_thread(admin_usernames):
            try:
                sent += await push.send_to(app, username, GROUP, {
                    "title": "Model PC", "body": text, "link": "#/models/manage?at=pc", "tag": "logos-model-pc"})
            except Exception as e:
                logger.info("model PC watch: an alert was not sent (%s)", type(e).__name__)
    if now_told != told:
        _keep(path, now_told)
    return sent


async def start(app: Any) -> None:
    async def loop() -> None:
        await asyncio.sleep(30)
        while True:
            try:
                await check_once(app)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("model PC watch: check failed: %s", type(exc).__name__)
            await asyncio.sleep(CHECK_SECONDS)
    app["model_pc_watch"] = asyncio.create_task(loop())

    async def stop(_app: Any) -> None:
        _app["model_pc_watch"].cancel()
    app.on_cleanup.append(stop)
