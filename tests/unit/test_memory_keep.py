"""Tests for infra/agent-jobs/memory_keep.py (the fingerprint and the kept copies of an agent's own notes in
hermes's built-in memory, for the nightly tidy) and the monitor script that runs it."""
import importlib.util
import subprocess
from pathlib import Path

import pytest

JOBS = Path(__file__).resolve().parents[2] / "infra" / "agent-jobs"
INDEX = "BRAIN INDEX (automatic, 2026-01-01 10:50). Pages you have.\ntopics/wifi.md — Wifi: Router in the hall."
DAY = 86400


@pytest.fixture()
def mk(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    spec = importlib.util.spec_from_file_location("memory_keep", JOBS / "memory_keep.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.MEMORY.parent.mkdir(parents=True)
    return mod


def test_only_the_agents_own_notes_count(mk):
    text = f"{INDEX}\n§\nSam likes short answers.\n§\nAsk before deleting.\n"
    assert mk.own_notes(text) == "Sam likes short answers.\n§\nAsk before deleting."
    assert mk.own_notes(text.replace("10:50", "11:50").replace("Router", "The router")) == mk.own_notes(text)   # the index changing is nothing
    assert mk.own_notes(INDEX) == "" and mk.own_notes("") == ""


def test_a_copy_is_kept_when_the_notes_changed_and_old_ones_go(mk, capsys):
    now = 1_800_000_000.0
    mk.MEMORY.write_text(f"{INDEX}\n§\nSam likes short answers.\n")
    assert mk.keep(mk.own_notes(mk.MEMORY.read_text()), mk.KEPT, now)
    (first,) = sorted(mk.KEPT.glob("*.md"))
    assert first.read_text() == "Sam likes short answers." and oct(first.stat().st_mode)[-3:] == "600"
    assert not mk.keep("Sam likes short answers.", mk.KEPT, now + DAY)           # the same: no new copy
    assert mk.keep("Changed again.", mk.KEPT, now + 60)                          # changed again the same day: a copy of its own
    assert first.read_text() == "Sam likes short answers." and len(list(mk.KEPT.glob("*.md"))) == 2
    assert sorted(mk.KEPT.glob("*.md"))[-1].read_text() == "Changed again."      # and it sorts as the newest
    for d in range(1, 20):
        assert mk.keep(f"Note {d}.", mk.KEPT, now + d * DAY)
    assert len(list(mk.KEPT.glob("*.md"))) == mk.KEEP and not first.exists()
    assert not mk.keep("", mk.KEPT, now + 30 * DAY)                              # nothing to keep


def test_the_fingerprint_follows_the_notes_not_the_index(mk, capsys):
    mk.MEMORY.write_text(f"{INDEX}\n§\nSam likes short answers.\n")
    mk.main(); one = capsys.readouterr().out
    mk.MEMORY.write_text(f"{INDEX.replace('10:50', '11:50')}\n§\nSam likes short answers.\n")
    mk.main(); two = capsys.readouterr().out
    mk.MEMORY.write_text(f"{INDEX}\n§\nSam likes short answers, in French.\n")
    mk.main(); three = capsys.readouterr().out
    assert one.startswith("memory ") and one == two != three and "Sam" not in one


def test_the_monitor_script_is_plain_sh_and_never_fails_without_a_brain():
    script = JOBS / "brain_inbox_state.sh"
    assert subprocess.run(["sh", "-n", str(script)]).returncode == 0
    done = subprocess.run(["sh", str(script)], capture_output=True, text=True)       # no /opt/data here
    assert done.returncode == 0 and done.stderr == ""
    assert "reactions 0" in done.stdout.splitlines()               # reactions not yet made into rules: part of the fingerprint
