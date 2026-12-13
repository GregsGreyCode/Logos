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
    # a suite that prints nothing for a long time, with a child of its own (the sandbox exec); its pid written whole
    _fake_eval(tmp_path, "import os, subprocess, sys, time\n"
                         "print('running noticeboard ...', flush=True)\n"
                         "p = subprocess.Popen(['sleep', '60'])\n"
                         f"open({str(pid_file) + '.new'!r}, 'w').write(str(p.pid))\n"
                         f"os.replace({str(pid_file) + '.new'!r}, {str(pid_file)!r})\n"
                         "time.sleep(60)\n")
    # The run's 1 s counts from when the suite has its child (13 Dec: on a busy machine Python's start and the
    # Popen took longer than 1 s, and the suite was stopped with its pid file opened but not yet written).

    class FromTheChild(tg_script.tg.Watch):
        def check(self, t):
            if not pid_file.exists():
                self.started = t
                return None
            return super().check(t)
    monkeypatch.setattr(tg_script.tg, "Watch", FromTheChild)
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


def _kept_people(tmp_path):
    """A removed person's graveyard and a copy from before an import, as gateway/people.py and agent_import.py make them."""
    import io
    import json
    import tarfile
    people = tmp_path / "people"

    def tgz(name):
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz") as t:
            data = f"in {name}".encode()
            info = tarfile.TarInfo("./note.md")
            info.size = len(data)
            t.addfile(info, io.BytesIO(data))
        return buf.getvalue()
    g = people / "graveyard" / "dan"
    g.mkdir(parents=True)
    files = {}
    for f in ("home.tar.gz", "brain.tar.gz"):
        (g / f).write_bytes(tgz(f))
        files[f] = {"bytes": (g / f).stat().st_size, "sha256": hashlib.sha256((g / f).read_bytes()).hexdigest()}
    (g / "meta.json").write_text(json.dumps({"username": "dan", "agent": "dan", "removed_at": 100, "delete_after": 200, "files": files}))
    c = people / "import-copies" / "bo" / ("c" * 16)
    c.mkdir(parents=True)
    (c / "brain.tar.gz").write_bytes(tgz("brain"))
    with tarfile.open(c / "home.tar", "w") as t:
        t.add(c / "brain.tar.gz", arcname="./x")
    (c / "meta.json").write_text(json.dumps({"id": "c" * 16, "agent": "bo", "made": 150, "delete_after": 300, "why": "import",
                                             "complete": True, "files": {"brain.tar.gz": {"bytes": (c / "brain.tar.gz").stat().st_size, "entries": 1},
                                                                         "home.tar": {"bytes": (c / "home.tar").stat().st_size, "entries": 1}}}))
    (people / "import-copies" / "bo" / ".gone-dddddddddddddddd").mkdir()            # set aside for deleting: not a copy
    return people


def test_backup_takes_the_kept_copies_checked(tmp_path):
    import tarfile
    backup = _script("logos-backup-export")
    people = _kept_people(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    kept = backup.export_kept(out, people)
    assert [k["file"] for k in kept] == ["kept-removed-dan.tar", f"kept-import-bo-{'c' * 16}.tar"]
    dan, bo = kept
    assert dan == {"file": "kept-removed-dan.tar", "person": "dan", "agent": "dan", "why": "removed", "made": 100,
                   "kept_until": 200, "in_backup": True, "bytes": (out / "kept-removed-dan.tar").stat().st_size}
    assert bo["why"] == "import" and bo["id"] == "c" * 16 and bo["kept_until"] == 300 and bo["in_backup"]
    # Unpacked into the people folder, each is where Logos keeps it
    back = tmp_path / "back"
    for k in kept:
        with tarfile.open(out / k["file"]) as t:
            t.extractall(back)
    assert (back / "graveyard" / "dan" / "meta.json").is_file() and (back / "graveyard" / "dan" / "brain.tar.gz").is_file()
    assert (back / "import-copies" / "bo" / ("c" * 16) / "home.tar").is_file()


def test_a_kept_copy_that_fails_its_check_is_left_out_not_the_backup(tmp_path, capsys):
    backup = _script("logos-backup-export")
    people = _kept_people(tmp_path)
    (people / "graveyard" / "dan" / "brain.tar.gz").write_bytes(b"changed")
    (people / "import-copies" / "bo" / ("c" * 16) / "home.tar").write_bytes(b"cut")
    out = tmp_path / "out"
    out.mkdir()
    dan, bo = backup.export_kept(out, people)
    assert not dan["in_backup"] and "checksum" in dan["problem"]
    assert not bo["in_backup"] and "size" in bo["problem"]
    assert not list(out.iterdir())
    assert "left out" in capsys.readouterr().err


def test_no_kept_copies_no_entries(tmp_path):
    backup = _script("logos-backup-export")
    assert backup.export_kept(tmp_path, tmp_path / "nobody") == []
