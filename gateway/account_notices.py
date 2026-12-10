"""Telling a person when someone else changes their account (4 Dec): their role (Logos admin or member), whether they
are their household's admin, or their password reset (People › a person, gateway/people_api.py).

The notification says only what happened and who did it ("Your password was reset by Sam"): never a link, a password or
anything else. It is kept in ``<LOGOS_HOME>/account-notices.json`` (0600) for the Notifications screen (kind
``account``, gateway/notify_prefs.py: Alert or Quiet, never Off: it is about the person's own sign-in) and sent to their
phones at Alert (gateway/push.py), which reaches a phone even while the person is signed out. Whoever made the change is
not told about their own change. Standard library only, apart from the push.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

logger = logging.getLogger(__name__)

FILE = "account-notices.json"
KEEP_S = 30 * 86400
KEEP = 200
GROUP = "account"               # notify_prefs.GROUPS
PAGE = "#/settings"


def words(what: str, by_name: str, household: str = "") -> str:
    """The title: what happened, and who did it."""
    who = by_name.strip() or "Someone"
    return {
        "password_reset": f"Your password was reset by {who}",
        "role_admin": f"{who} made you a Logos admin",
        "role_user": f"{who} made you an ordinary member (no longer a Logos admin)",
        "household_admin_on": f"{who} made you the household admin of {household or 'your household'}",
        "household_admin_off": f"{who} made you no longer the household admin of {household or 'your household'}",
    }[what]


def _path(env: Optional[Mapping[str, str]] = None) -> Path:
    env = env if env is not None else os.environ
    return Path(env.get("LOGOS_HOME") or Path(env.get("HOME") or Path.home()) / ".logos") / FILE


def _load(path: Path) -> List[dict]:
    try:
        data = json.loads(path.read_text())
        return [a for a in data if isinstance(a, dict)] if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def record(person: str, title: str, now: Optional[float] = None, env: Optional[Mapping[str, str]] = None,
           link: str = "") -> dict:
    now = time.time() if now is None else now
    path = _path(env)
    items = [a for a in _load(path) if now - float(a.get("ts") or 0) < KEEP_S]
    item = {"id": f"account:{int(now * 1000)}", "user": str(person).strip().lower(), "ts": now, "title": str(title)}
    if link:
        item["link"] = str(link)
    items = (items + [item])[-KEEP:]
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(items, f)
    os.replace(tmp, path)
    return item


def notifications_for(username: str, now: Optional[float] = None, env: Optional[Mapping[str, str]] = None) -> List[dict]:
    """Items for GET /api/v2/notifications."""
    now = time.time() if now is None else now
    me = str(username or "").strip().lower()
    return [{"id": a["id"], "kind": "account", "type": "update", "ts": a["ts"], "title": a.get("title") or "",
             "text": "", "link": a.get("link") or PAGE}
            for a in _load(_path(env)) if a.get("user") == me and now - float(a.get("ts") or 0) < KEEP_S]


async def tell(app: Any, person: str, by: Mapping[str, Any], what: str, household: str = "",
               env: Optional[Mapping[str, str]] = None) -> bool:
    """Keep the notification and alert the person's phones. Nothing for a change someone made to their own account.
    Never raises: the change stays made whatever happens here. True when told."""
    person = str(person or "").strip().lower()
    if not person or person == str(by.get("username") or "").strip().lower():
        return False
    title = words(what, str(by.get("display_name") or by.get("username") or ""), household)
    return await say(app, person, title, PAGE, env)


async def say(app: Any, person: str, title: str, link: str = PAGE, env: Optional[Mapping[str, str]] = None) -> bool:
    """Keep a notification with these words and alert the person's phones; ``link`` is the page it opens. Also for
    something of theirs that waits on them (10 Dec: someone to add to the Logos app at Spotify). Never raises."""
    try:
        await asyncio.to_thread(record, person, title, None, env, link if link != PAGE else "")
    except OSError as e:
        logger.warning("account: could not keep the notification: %s", e)
        return False
    try:
        from gateway import push
        if hasattr(app, "get"):
            await push.send_to(app, person, GROUP, {"title": title, "body": "", "link": link, "room": "account"})
    except Exception as e:
        logger.warning("account: phone alert failed: %s", type(e).__name__)
    return True
