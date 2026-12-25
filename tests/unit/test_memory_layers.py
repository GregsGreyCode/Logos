"""What each agent keeps, in numbers (gateway/memory_layers.py): the helper's script on a real file, and the read."""
from __future__ import annotations

import shutil
import subprocess
from types import SimpleNamespace

import pytest

from gateway import memory_layers as ml
from gateway import model_stats as ms

INDEX = "BRAIN INDEX (42 pages)\n- people/sam.md: Sam, a neighbour\n- topics/café.md: where the coffee is good"
NOTES = ["Sam likes short answers.", "Never book before 9.\nNot even on Mondays."]


def _count(tmp_path, text, brain=True):
    """The helper's script run here, with /v and /b put under tmp_path."""
    (tmp_path / "v" / "memories").mkdir(parents=True)
    if text is not None:
        (tmp_path / "v" / "memories" / "MEMORY.md").write_text(text, encoding="utf-8")
    if brain:
        (tmp_path / "b" / "people").mkdir(parents=True)
        (tmp_path / "b" / "people" / "sam.md").write_text("# Sam")
        (tmp_path / "b" / "index.md").write_text("# Index")                              # not a page of the list
        (tmp_path / "b" / "topics").mkdir()
        (tmp_path / "b" / "topics" / "tea.md").write_text("# Tea")
        (tmp_path / "b" / "topics" / "tea.sync-conflict-1.md").write_text("# Tea")
        (tmp_path / "b" / ".git").mkdir()
        (tmp_path / "b" / ".git" / "x.md").write_text("no")
    script = ml._COUNT.replace("/v/", f"{tmp_path}/v/").replace("/b", f"{tmp_path}/b")
    return subprocess.run(["sh", "-c", script], capture_output=True, text=True).stdout


@pytest.mark.skipif(not shutil.which("awk"), reason="needs awk")
def test_the_script_counts_the_page_list_the_notes_and_the_brains_pages(tmp_path):
    text = "\n§\n".join([INDEX, *NOTES])
    got = ml.parse(_count(tmp_path, text), 12000)
    assert got["total"] == len(text) and got["notes"] == 2 and got["pages"] == 2          # characters, not bytes; no hidden folder
    assert abs(got["index"] - len(INDEX)) <= 1 and got["own"] == got["total"] - got["index"]
    assert got["free"] == 12000 - len(text) and got["limit"] == 12000


@pytest.mark.skipif(not shutil.which("awk"), reason="needs awk")
def test_no_memory_yet_and_no_brain(tmp_path):
    got = ml.parse(_count(tmp_path, None, brain=False).replace(f"{tmp_path}", ""), 12000)
    assert got == {"limit": 12000, "total": 0, "index": 0, "own": 0, "free": 12000, "notes": 0}
    assert ml.parse("nothing useful", 12000) is None


def test_read_mounts_read_only_never_makes_a_volume_and_is_kept_five_minutes():
    calls = []

    def run(cmd, **_):
        calls.append(cmd)
        if cmd[:3] == ["docker", "volume", "inspect"]:
            return SimpleNamespace(returncode=0 if cmd[3] == "logos-home-gary" else 1, stdout="")
        return SimpleNamespace(returncode=0, stdout="total 900\nindex 400\nnotes 3\n")
    rt = SimpleNamespace(runner=SimpleNamespace(run=run))
    ml._cache.clear()
    got = ml.read(rt, "gary", 12000, now=1000.0)
    assert got == {"limit": 12000, "total": 900, "index": 400, "own": 500, "free": 11100, "notes": 3}
    ran = next(c for c in calls if c[:2] == ["docker", "run"])
    assert "logos-home-gary:/v:ro" in ran and ran[ran.index("--network") + 1] == "none"
    assert not any("logos-brain-gary" in part for part in ran)                             # no brain volume: not mounted, so not made
    n = len(calls)
    assert ml.read(rt, "gary", 12000, now=1200.0) == got and len(calls) == n               # kept
    ml.read(rt, "gary", 12000, now=1400.0)
    assert len(calls) > n
    assert ml.read(rt, "nobody", 12000, now=1000.0) is None                                # no home here
    ml._cache.clear()


def test_keeps_names_only_the_agents_asked_for_with_a_page_list(monkeypatch):
    from gateway import dashboard_api
    monkeypatch.setattr(dashboard_api, "_local_definitions", lambda rt: {
        "gary": {}, "bela": {}, "plain": {"brain_index": False}, "bench": {"role": "test"}})
    monkeypatch.setattr(ml, "read", lambda rt, name, limit, now=0.0: {"limit": limit, "total": 10} if name != "bela" else None)
    assert ms.keeps(object()) == [{"agent": "gary", "limit": 12000, "total": 10}]
    assert ms.keeps(object(), only={"bela"}) == [] and ms.keeps(object(), only=set()) == []
