#!/bin/sh
# Monitor script for the nightly consolidation: prints a stable fingerprint of the inbox, of the reactions on the
# lessons page not yet made into rules, and of the agent's own notes in its built-in memory (memory_keep.py, which
# also keeps a dated copy of them before the tidy).
# Unchanged output since the last run means there is nothing new, so no model call is made.
if cd /opt/data/brain/inbox 2>/dev/null; then
  for f in $(ls *.md 2>/dev/null | sort); do printf '%s %s\n' "$(cksum < "$f" | cut -d' ' -f1)" "$f"; done
fi
n=$(grep -c ' this reply (.* reaction): ' /opt/data/brain/topics/lessons.md 2>/dev/null)
printf 'reactions %s\n' "${n:-0}"
[ -f /opt/data/scripts/memory_keep.py ] && HERMES_HOME=/opt/data python3 /opt/data/scripts/memory_keep.py
exit 0
