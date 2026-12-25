#!/usr/bin/env python3
"""The agent's own notes in hermes's built-in memory: a fingerprint of them, and a dated copy (no model involved).

The nightly tidy (consolidate.md) lets the agent merge, correct and move its own notes in MEMORY.md. This script is
run by that job's monitor script (brain_inbox_state.sh) just before, and does two things:

- prints ``memory <fingerprint>`` of the notes the agent wrote (never the brain index, which changes every hour), so
  the tidy also runs on a night when only the notes changed;
- keeps a copy of those notes as they are now in ``memory-kept/YYYY-MM-DD-HHMMSS.md`` when they differ from the newest copy, and at most KEEP copies: a tidy that lost or bent a note is undone by putting the entries back.

Prints nothing else unless something is wrong.
"""
import os
import sys
import time
import zlib
from pathlib import Path

HOME = Path(os.environ.get("HERMES_HOME", "/opt/data"))
MEMORY = HOME / "memories" / "MEMORY.md"
KEPT = HOME / "memory-kept"
DELIM = "\n§\n"                       # hermes's separator between memory entries
MARK = "BRAIN INDEX"                  # the managed entry (brain_index.py): not the agent's
KEEP = 14


def own_notes(text: str) -> str:
    """The entries the agent wrote, in their order, as MEMORY.md separates them."""
    return DELIM.join(e.strip() for e in text.split(DELIM.strip("\n")) if e.strip() and not e.strip().startswith(MARK))


def keep(notes: str, kept: Path, now: float) -> bool:
    """Save ``notes`` under the date and time unless the newest copy already says the same; True when a copy was written."""
    copies = sorted(kept.glob("*.md")) if kept.is_dir() else []
    if not notes or (copies and copies[-1].read_text(errors="ignore") == notes):
        return False
    kept.mkdir(parents=True, exist_ok=True)
    os.chmod(kept, 0o700)
    path = kept / f"{time.strftime('%Y-%m-%d-%H%M%S', time.localtime(now))}.md"      # in order by name
    path.write_text(notes)
    os.chmod(path, 0o600)
    for old in sorted(kept.glob("*.md"))[:-KEEP]:
        old.unlink()
    return True


def main() -> int:
    notes = own_notes(MEMORY.read_text(errors="ignore")) if MEMORY.exists() else ""
    try:
        keep(notes, KEPT, time.time())
    except OSError as exc:
        print(f"memory copy not kept: {exc}", file=sys.stderr)       # not on the fingerprint's own output
    print(f"memory {zlib.crc32(notes.encode()):08x}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
