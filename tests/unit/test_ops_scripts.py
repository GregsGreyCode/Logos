"""The ops scripts (scripts/logos-models, logos-backup-export, logos-testing-ground): a few pieces run here, with
made-up state only: no PC, no Docker, no model."""
import hashlib
import importlib.util
import os
import time
from importlib.machinery import SourceFileLoader
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]


def _script(name):
    loader = SourceFileLoader(f"logos_script_{name.replace('-', '_')}", str(REPO / "scripts" / name))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


class FakePC:
    def __init__(self, **view):
        self.v = {"linked": True, "seen_at": time.time() - 5, "game": "", "running": True, "applied": True,
                  "heard": True, "error": "", "downloads": [], "models": []}
        self.v.update(view)

    def view(self):
        return self.v


@pytest.mark.parametrize("downloads", [0, 2])
def test_models_pc_says_what_the_pc_left_out_once(monkeypatch, capsys, downloads):
    models = _script("logos-models")
    dl = [{"name": f"m{i}", "got": 2**30, "size": 2**31, "state": "running"} for i in range(downloads)]
    monkeypatch.setattr(models, "_load", lambda name: FakePC(error="qwen-x: file not found", downloads=dl))
    assert models.pc([]) == 0
    out = capsys.readouterr().out
    assert out.count("the PC left out: qwen-x: file not found") == 1
    assert out.count("downloading") == downloads


def test_backup_manifest_hash_reads_in_pieces(tmp_path):
    backup = _script("logos-backup-export")
    f = tmp_path / "vault-household.tar"
    data = os.urandom(3 * (1 << 20) + 17)
    f.write_bytes(data)
    assert backup.sha256_file(f) == hashlib.sha256(data).hexdigest()


def _fake_eval(tmp_path, body):
    (tmp_path / "scripts").mkdir(exist_ok=True)
    (tmp_path / "scripts" / "logos-eval").write_text(body)


def test_testing_ground_keeps_the_saved_result(tmp_path, monkeypatch):
    tg_script = _script("logos-testing-ground")
    monkeypatch.setattr(tg_script, "REPO", tmp_path)
    monkeypatch.setattr(tg_script, "services", lambda: {})
    (tmp_path / "results").mkdir()
    (tmp_path / "results" / "run.json").write_text("{}")
    _fake_eval(tmp_path, "print('running brain ...')\nprint('saved: results/run.json')\n")
    got = tg_script.run_eval("cand")
    assert got["path"] == tmp_path / "results" / "run.json" and got["stopped"] is None


def test_testing_ground_cap_stops_a_silent_suite_and_its_children(tmp_path, monkeypatch):
    tg_script = _script("logos-testing-ground")
    monkeypatch.setattr(tg_script, "REPO", tmp_path)
    monkeypatch.setattr(tg_script, "services", lambda: {})
    monkeypatch.setattr(tg_script.tg, "RUN_TIMEOUT_S", 1)
    monkeypatch.setattr(tg_script, "POLL_S", 0.2)
    monkeypatch.setattr(tg_script, "STOP_GRACE_S", 2)
    pid_file = tmp_path / "child.pid"
    # a suite that prints nothing for a long time, with a child of its own (the sandbox exec)
    _fake_eval(tmp_path, "import subprocess, sys, time\n"
                         "print('running noticeboard ...', flush=True)\n"
                         "p = subprocess.Popen(['sleep', '60'])\n"
                         f"open({str(pid_file)!r}, 'w').write(str(p.pid))\n"
                         "time.sleep(60)\n")
    started = time.time()
    got = tg_script.run_eval("cand")
    assert got["path"] is None and got["stopped"]["outcome"] == "out_of_time"
    assert time.time() - started < 15
    pid = int(pid_file.read_text())

    def gone():
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        try:
            return Path(f"/proc/{pid}/stat").read_text().split(")")[1].split()[0] == "Z"
        except OSError:
            return True
    deadline = time.time() + 5
    while not gone() and time.time() < deadline:
        time.sleep(0.05)
    assert gone()
