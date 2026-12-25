"""What each agent keeps, in numbers, for the Models page: its built-in memory (the page list, its own notes, the room
left under the limit) and its brain (how many pages). Counts and sizes only, never a name or a word.

The built-in memory is in the agent's home volume (``logos-home-<agent>``, ``memories/MEMORY.md``), the brain in
``logos-brain-<agent>``. Both are counted by one short-lived helper container with no network that mounts them
read-only (as gateway/vault_stats.py does), and the answer is kept for five minutes.
"""
from __future__ import annotations

import time
from typing import Any, Dict, Optional

HELPER = "alpine/git:latest"
TTL = 300.0
_cache: Dict[str, tuple] = {}

# An entry starts at the top of the file or after a line that is only "§" (infra/agent-jobs/brain_index.py DELIM);
# the page list is the entry that starts "BRAIN INDEX". wc -m counts characters, as the limit does (LANG is set for
# it). The brain's pages are those the page list lists: people, projects, topics and files.
_COUNT = r'''
f=/v/memories/MEMORY.md
if [ -f "$f" ]; then
  echo "total $(wc -m < "$f")"
  echo "index $(awk 'BEGIN{first=1} $0=="§"{first=1;next} first{keep=($0 ~ /^BRAIN INDEX/);first=0} keep' "$f" | wc -m)"
  echo "notes $(awk 'BEGIN{first=1;n=0} $0=="§"{first=1;next} first{if($0 !~ /^BRAIN INDEX/ && $0 != "")n++;first=0} END{print n}' "$f")"
else
  echo "total 0"; echo "index 0"; echo "notes 0"
fi
if [ -d /b ]; then
  echo "pages $(cd /b && find people projects topics files -type f -name '*.md' -not -path '*/.*' 2>/dev/null | grep -vc 'sync-conflict')"
  echo "brain_kb $(du -sk /b 2>/dev/null | cut -f1)"
fi
'''


def parse(out: str, limit: int) -> Optional[Dict[str, int]]:
    """``{"limit", "total", "index", "own", "free", "notes", "pages"?, "brain_kb"?}`` from the helper's lines."""
    got: Dict[str, int] = {}
    for line in out.splitlines():
        k, _, v = line.partition(" ")
        if v.strip().isdigit():
            got[k] = int(v)
    if "total" not in got:
        return None
    total, index = got["total"], min(got.get("index", 0), got["total"])
    out_: Dict[str, int] = {"limit": int(limit), "total": total, "index": index, "own": max(0, total - index),
                            "free": max(0, int(limit) - total), "notes": got.get("notes", 0)}
    for k in ("pages", "brain_kb"):
        if k in got:
            out_[k] = got[k]
    return out_


def read(runtime: Any, agent: str, limit: int, now: float = 0.0) -> Optional[Dict[str, int]]:
    """The agent's memory and brain in numbers, or None when it has no home here (or it cannot be read).
    Blocks: run it in a thread."""
    now = now or time.time()
    hit = _cache.get(agent)
    if hit and now - hit[0] < TTL:
        return hit[1]
    home, brain = f"logos-home-{agent}", f"logos-brain-{agent}"
    stats = None
    try:
        run = runtime.runner.run
        if run(["docker", "volume", "inspect", home]).returncode == 0:
            cmd = ["docker", "run", "--rm", "--network", "none", "-e", "LANG=C.UTF-8", "-v", f"{home}:/v:ro"]
            if run(["docker", "volume", "inspect", brain]).returncode == 0:     # never made by this: -v would make one
                cmd += ["-v", f"{brain}:/b:ro"]
            p = run(cmd + ["--entrypoint", "sh", HELPER, "-c", _COUNT])
            if p.returncode == 0:
                stats = parse(p.stdout if isinstance(p.stdout, str) else p.stdout.decode(errors="replace"), limit)
    except Exception:
        stats = None
    _cache[agent] = (now, stats)
    return stats
