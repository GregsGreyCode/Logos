"""What each agent did today: counts, never content (F42's "Agents today", and the Prometheus /metrics).

Every time an agent sends a text message, its logos-alert-text plugin tells Logos (gateway/alert_text.py).
Logos already counts that: per agent and day, how many messages, and when the last one went, plus a total
that only ever grows (so a Prometheus counter behaves). Kept in ``activity.json`` beside ``push.db``;
days older than 62 are dropped. No text and no room: only the agent's name and numbers.

Per person too (5 Dec, the household admin's call): Agents today on Home shows each person only what happened in
the chats they are in, so a shared agent's count is not everyone's. The plugin says which room each message went to;
gateway/alert_text.py turns that into the logins of the people who were in it (a speaker exchange counts only for
the person the speaker recognised) and :meth:`Activity.seen_by` adds one for each of them. The household-wide
numbers stay for Prometheus and the Activity page.

S6.6 (the activity timeline): when someone pressed Stop on an agent's reply in the app, the time alone, so the
timeline says "Stopped" rather than "Failed" (gateway/run_timeline.py). The last week is kept.
"""
from __future__ import annotations

import json
import os
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any, Dict, Optional

KEEP_DAYS = 62                # two months: the Activity dashboard compares 30 days with the 30 before
KEEP_STOPS = 50              # Stop presses kept per agent...
STOPS_FOR = 7 * 86400        # ...for a week
FILE = "activity.json"


def day_of(ts: float) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(ts))


class Activity:
    def __init__(self, folder: Path, clock=time.time):
        self.path = Path(folder) / FILE
        self.clock = clock
        self.lock = threading.Lock()
        self.seen = deque(maxlen=500)             # event ids counted, so a repeated note counts once
        self.data: Dict[str, Any] = {"days": {}, "totals": {}, "stops": {}}
        try:
            loaded = json.loads(self.path.read_text())
            if isinstance(loaded, dict):
                self.data = {"days": dict(loaded.get("days") or {}), "totals": dict(loaded.get("totals") or {}),
                             "stops": dict(loaded.get("stops") or {})}
        except (OSError, ValueError):
            pass

    def record(self, agent: str, event_id: str = "") -> bool:
        """One message sent by ``agent`` just now. False when this message was counted already."""
        with self.lock:
            if event_id:
                if event_id in self.seen:
                    return False
                self.seen.append(event_id)
            now = self.clock()
            today = self.data["days"].setdefault(day_of(now), {})
            row = today.setdefault(agent, {"n": 0, "last": 0})
            row["n"] += 1
            row["last"] = int(now)
            self.data["totals"][agent] = int(self.data["totals"].get(agent, 0)) + 1
            for d in sorted(self.data["days"])[:-KEEP_DAYS]:
                del self.data["days"][d]
            self._save()
            return True

    def seen_by(self, agent: str, people, at: Optional[float] = None) -> None:
        """That message of ``agent``'s (sent at ``at``) went to a chat these people (logins) are in."""
        people = sorted({str(p) for p in people or [] if p})
        if not people:
            return
        with self.lock:
            at = self.clock() if at is None else at
            day = self.data["days"].get(day_of(at))
            row = (day or {}).get(agent)
            if row is None:                       # recorded, then the day dropped: nothing to add to
                return
            mine = row.setdefault("people", {})
            for p in people:
                r = mine.setdefault(p, {"n": 0, "last": 0})
                r["n"] += 1
                r["last"] = max(int(r.get("last", 0)), int(at))
            self._save()

    def stopped(self, agent: str) -> None:
        """Someone stopped one of ``agent``'s replies just now."""
        with self.lock:
            now = self.clock()
            kept = [t for t in self.data["stops"].get(agent, []) if now - t < STOPS_FOR]
            self.data["stops"][agent] = (kept + [int(now)])[-KEEP_STOPS:]
            self._save()

    def stops(self, agent: str) -> list:
        return [int(t) for t in self.data["stops"].get(agent, [])]

    def _save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as f:
                json.dump(self.data, f)
            os.replace(tmp, self.path)
        except OSError:
            pass                                  # counting is never worth breaking a reply's alert for

    def today(self, agent: str) -> Dict[str, int]:
        row = (self.data["days"].get(day_of(self.clock())) or {}).get(agent) or {}
        return {"messages": int(row.get("n", 0)), "last": int(row.get("last", 0)) or 0}

    def today_for(self, agent: str, person: str) -> Dict[str, int]:
        """Like :meth:`today`, counting only messages in chats ``person`` is in."""
        row = (self.data["days"].get(day_of(self.clock())) or {}).get(agent) or {}
        mine = (row.get("people") or {}).get(person) or {}
        return {"messages": int(mine.get("n", 0)), "last": int(mine.get("last", 0)) or 0}

    def last_ever_for(self, agent: str, person: str) -> int:
        """The latest message in ``person``'s chats with ``agent``, on any kept day (0 when none)."""
        best = 0
        for day in self.data["days"].values():
            best = max(best, int((((day.get(agent) or {}).get("people") or {}).get(person) or {}).get("last", 0)))
        return best

    def per_day(self, agent: str, since_day: str) -> Dict[str, int]:
        """Messages sent per day from ``since_day`` on (the Activity dashboard)."""
        return {d: int((row.get(agent) or {}).get("n", 0)) for d, row in self.data["days"].items()
                if d >= since_day and (row.get(agent) or {}).get("n")}

    def last_ever(self, agent: str) -> int:
        """The latest message time on any kept day (0 when never)."""
        best = 0
        for day in self.data["days"].values():
            best = max(best, int((day.get(agent) or {}).get("last", 0)))
        return best

    def total(self, agent: str) -> int:
        return int(self.data["totals"].get(agent, 0))

    def agents(self) -> list:
        return sorted(self.data["totals"])
