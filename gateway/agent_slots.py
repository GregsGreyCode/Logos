"""Each agent's own time slot for its routine work (4 Dec).

The model answers one request at a time, and every agent used to get the same schedules, so at a quarter
past the hour each agent's mail check, plan-kinds check and so on queued for it together. Now each agent
has a slot: a small number, given once and kept, and the jobs that use the model run at that slot's own
minutes. Slot 0 keeps the times as written; the others move a few minutes on.

- The slots are kept in ``agent-slots.json`` beside Logos's other state (``~/.logos``), ``{name: slot}``.
  A slot never changes once given, so adding or removing an agent does not move the others.
- The household agent gets 0; people's agents get the next free number from 1, in the order they were
  created (when several are first seen together).
- Every 15 minutes: slots 0, 1, 2 run at :00, :05 and :10 past each quarter; more agents fill the gaps
  between (slot 3 at :02, slot 4 at :07, …). Every 10 minutes and hourly jobs are spread the same way.
- Daily and weekly jobs: 0, 20 or 40 minutes after the written time (then 10, 30, 50 …), on the same day.
- Morning briefings keep each person's chosen time; only when two agents' briefings would go at the
  same minute does the later slot's move 3 minutes on.
- Jobs that never call the model (brain-commit, brain-index, lists-mirror, model-watch …) keep their times;
  the plain fallbacks follow their job (changes-check moves with the slot, as what changed does). An explicit schedule (``schedules: {job: "cron"}`` in an agent's yaml,
  or a time chosen in Agents › Routines) always wins.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Optional

FILE = "agent-slots.json"
#: Logos's jobs that call the model (or wake it through a monitor script): these get the agent's slot.
MODEL_JOBS = ("mail-calendar", "plan-kinds", "noticeboard-check", "vault-digest", "consolidate", "weekly-digest",
              "changes-daily", "changes-week", "thread-summaries")
BRIEFING_STEP = 3            # minutes a later slot's briefing moves when it would go with another's


def slots_file(env: Mapping[str, str]) -> Path:
    home = env.get("LOGOS_HOME") or Path(env.get("HOME") or Path.home()) / ".logos"
    return Path(home) / FILE


def load(env: Mapping[str, str]) -> dict:
    try:
        data = json.loads(slots_file(env).read_text())
    except (OSError, ValueError):
        return {}
    return {str(k): int(v) for k, v in data.items() if isinstance(v, int)} if isinstance(data, dict) else {}


def _save(env: Mapping[str, str], data: Mapping[str, int]) -> None:
    path = slots_file(env)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(dict(data), indent=2, sort_keys=True))
    os.replace(tmp, path)


def assign(env: Mapping[str, str], name: str, candidates: Callable[[], Iterable[tuple[str, bool, float]]]) -> int:
    """The slot of ``name``, given now if it has none. ``candidates()`` (asked only then) lists the agents to
    give a slot together, ``name`` among them: ``(name, is_household, created)``. Household first, then by
    when each was created."""
    data = load(env)
    if name in data:
        return data[name]
    used = set(data.values())
    for other, household, _created in sorted(candidates(), key=lambda c: (not c[1], c[2], c[0])):
        if other in data:
            continue
        slot = 0 if household and 0 not in used else next(i for i in range(1, len(used) + 2) if i not in used)
        data[other] = slot
        used.add(slot)
    if name not in data:          # candidates() left it out
        data[name] = next(i for i in range(1, len(used) + 2) if i not in used)
    _save(env, data)
    return data[name]


def spread(slot: int, period: int) -> int:
    """Minutes into ``period`` for this slot: thirds first (0, 1/3, 2/3), then halfway between them, and so
    on, so any number of agents sits evenly apart and a slot's place never depends on how many there are."""
    n, half, frac = slot // 3, 0.5, 0.0
    while n:                                   # 0, 1/2, 1/4, 3/4, … (van der Corput)
        frac += half * (n & 1)
        n >>= 1
        half /= 2
    return int(((slot % 3) + frac) / 3 * period) % period


def shift(schedule: str, slot: int) -> str:
    """A cron schedule moved to this slot's minutes: every N minutes (N divides 60), hourly, or daily/weekly
    (a plain minute and hour; the day is kept, so a time that would pass midnight stays in its hour). Any
    other shape is left alone."""
    parts = schedule.split()
    if len(parts) != 5 or not slot:
        return schedule
    minute, hour = parts[0], parts[1]
    if minute.startswith("*/") and minute[2:].isdigit() and hour == "*" and 60 % int(minute[2:]) == 0:
        every = int(minute[2:])
        if every <= 1:
            return schedule
        start = spread(slot, every)
        return " ".join([",".join(str(m) for m in range(start, 60, every))] + parts[1:])
    if minute.isdigit() and hour == "*":
        return " ".join([str((int(minute) + spread(slot, 60)) % 60)] + parts[1:])
    if minute.isdigit() and hour.isdigit():
        h, m = int(hour), int(minute)
        total = h * 60 + m + spread(slot, 60)
        if total >= 24 * 60:                   # keep the day: stay in the written hour
            return " ".join([str((m + spread(slot, 60)) % 60), str(h)] + parts[2:])
        return " ".join([str(total % 60), str(total // 60)] + parts[2:])
    return schedule


def job_schedule(agent: Mapping[str, Any], job: str, default: str, slot: int, explicit: Optional[str] = None) -> str:
    """When one of Logos's model jobs runs for this agent: ``schedules: {job: ...}`` in its definition, else the
    explicit time it was given (a Routines choice, ``consolidation.schedule`` …), else ``default`` at its slot."""
    own = (agent.get("schedules") or {}).get(job)
    if own:
        return str(own)
    if explicit:
        return str(explicit)
    return shift(default, slot) if job in MODEL_JOBS else default


def briefing_time(schedule: str, taken: Iterable[str]) -> str:
    """A briefing's time, 3 minutes on (again, as needed) while it would go with one already ``taken``."""
    def plain(s: str) -> str:
        p = s.split()
        return " ".join([str(int(p[0])), str(int(p[1]))] + p[2:]) if len(p) == 5 and p[0].isdigit() and p[1].isdigit() else s
    taken = {plain(t) for t in taken}
    parts = schedule.split()
    if len(parts) != 5 or not (parts[0].isdigit() and parts[1].isdigit()):
        return schedule
    total = int(parts[1]) * 60 + int(parts[0])
    while " ".join([str(total % 60), str(total // 60)] + parts[2:]) in taken and total + BRIEFING_STEP < 24 * 60:
        total += BRIEFING_STEP
    return " ".join([str(total % 60), str(total // 60)] + parts[2:])
