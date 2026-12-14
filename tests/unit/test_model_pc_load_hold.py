"""No model is loaded on the model PC for an agent's start-up (deploy, logos-agent up, logos-models local load)
while a game runs there, or while the watcher that pauses the model for games has gone quiet."""
import json
import sys
from pathlib import Path

import pytest

from gateway import model_pc, model_pc_watch

sys.path.insert(0, str(Path(__file__).parent))
from test_agent_runtime import FakeRunner, repo, rt  # noqa: F401,E402
from test_ops_scripts import _script  # noqa: E402

NOW = 1_000_000.0
MODEL = {"provider": "lmstudio", "base_url": "http://10.0.0.5:1234/v1", "default": "some/model", "context_length": 65536}


def pc(tmp_path, seen=None, linked=True):
    path = tmp_path / "cfg" / "model-pc.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    if linked:
        path.write_text(json.dumps({"hash": "x"}))
    if seen is not None:
        model_pc.seen_path(path).write_text(json.dumps(seen))
    return path


def test_a_game_means_no_load(tmp_path):
    why = model_pc.load_hold(pc(tmp_path, {"at": NOW - 10, "game": "deadlock"}), NOW)
    assert why == "a game (deadlock) is running on the model PC"


def test_a_silent_watcher_means_no_load(tmp_path):
    why = model_pc.load_hold(pc(tmp_path, {"at": NOW - 12 * 60}), NOW)
    assert why == "the model PC's watcher has not reported for 12 min, so a game could be running"


def test_silence_rule_is_the_watch_constant(tmp_path):
    p = pc(tmp_path, {"at": NOW - model_pc_watch.SILENT_AFTER})
    assert model_pc.load_hold(p, NOW) == ""
    assert model_pc.load_hold(p, NOW + 1) != ""


def test_healthy_pc_loads(tmp_path):
    assert model_pc.load_hold(pc(tmp_path, {"at": NOW - 10, "game": "", "running": True}), NOW) == ""


def test_no_pc_linked_loads(tmp_path):
    assert model_pc.load_hold(pc(tmp_path, {"at": NOW - 9999, "game": "x"}, linked=False), NOW) == ""
    assert model_pc.load_hold(tmp_path / "none" / "model-pc.json", NOW) == ""


def test_a_pc_that_never_reported_loads(tmp_path):
    assert model_pc.load_hold(pc(tmp_path, None), NOW) == ""


def _env(repo, seen):
    cfg = repo / ".test-config" / "logos"
    cfg.mkdir(parents=True, exist_ok=True)
    (cfg / model_pc.CONFIG_FILE).write_text(json.dumps({"hash": "x"}))
    model_pc.seen_path(cfg / model_pc.CONFIG_FILE).write_text(json.dumps(seen))


def test_start_up_skips_the_load_and_carries_on(repo, capsys):
    import time
    _env(repo, {"at": time.time() - 5, "game": "deadlock"})
    runner = FakeRunner()
    rt(repo, runner).ensure_model(MODEL)
    assert runner.http_calls == []
    assert capsys.readouterr().out == "model not loaded: a game (deadlock) is running on the model PC\n"


def test_start_up_loads_on_a_healthy_pc(repo, capsys):
    import time
    _env(repo, {"at": time.time() - 5, "game": ""})
    runner = FakeRunner()
    rt(repo, runner).ensure_model(MODEL)
    assert runner.http_calls and "loaded some/model" in capsys.readouterr().out


def test_anyway_overrides_for_the_explicit_command_only(monkeypatch, capsys):
    models = _script("logos-models")

    class Held:
        def load_hold(self):
            return "a game (deadlock) is running on the model PC"
    monkeypatch.setattr(models, "_load", lambda name: Held())
    assert models.pc_hold([]) is False
    assert capsys.readouterr().out == ("model not loaded: a game (deadlock) is running on the model PC "
                                       "(--anyway loads it regardless)\n")
    assert models.pc_hold(["--anyway"]) is True
    assert "loading anyway" in capsys.readouterr().out


def test_pc_files_shows_a_split_model_as_one_line(monkeypatch, capsys):
    """14 Dec: `pc files` names a model in several files once, by its first part, with the size of all its parts."""
    models = _script("logos-models")
    G = 2 ** 30
    rows = model_pc.group_parts([{"path": "C:\\llama\\models\\M-00001-of-00002.gguf", "size": 3 * G},
                                 {"path": "C:\\llama\\models\\M-00002-of-00002.gguf", "size": 2 * G},
                                 {"path": "C:\\llama\\models\\H-00001-of-00003.gguf", "size": G},
                                 {"path": "C:\\llama\\models\\W.gguf", "size": 4 * G}])

    class Pc:
        def view(self):
            return {"files": rows}
    monkeypatch.setattr(models, "_load", lambda name: Pc())
    assert models.pc(["files"]) == 0
    assert capsys.readouterr().out == ("   5.0 GB  C:\\llama\\models\\M-00001-of-00002.gguf  (2 parts)\n"
                                       "   1.0 GB  C:\\llama\\models\\H-00001-of-00003.gguf  (3 parts, 2 missing)\n"
                                       "   4.0 GB  C:\\llama\\models\\W.gguf\n")
