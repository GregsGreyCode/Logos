"""The Python scripts in scripts/ run with the repository's venv however they are started (clean install,
12 Dec: `scripts/logos-calendar` failed with "ModuleNotFoundError: gateway" unless the venv was activated)."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
GUARDED = ["logos-agent", "logos-backlog", "logos-calendar", "logos-changelog", "logos-eval", "logos-mail",
           "logos-matrix", "logos-models", "logos-rotate", "logos-shopify", "logos-testing-ground"]
#: A Python outside any venv: the one this venv was made from.
BASE_PYTHON = next((p for p in (Path(sys.base_prefix) / "bin" / "python3", Path("/usr/bin/python3")) if p.exists()), None)


@pytest.mark.parametrize("name", GUARDED)
def test_each_script_runs_again_with_the_repo_venv(name):
    text = (REPO / "scripts" / name).read_text()
    guard = text.index('if __name__ == "__main__" and sys.prefix == sys.base_prefix:')
    first_gateway = min(i for i in (text.find("from gateway"), text.find("import gateway"),
                                    text.find('REPO / "gateway"')) if i >= 0)
    assert guard < first_gateway


@pytest.mark.skipif(BASE_PYTHON is None, reason="no Python outside a venv here")
@pytest.mark.parametrize("venv", ["venv", ".venv"])
def test_started_outside_a_venv_it_reexecs_with_the_repo_venv(tmp_path, venv):
    (tmp_path / "scripts").mkdir()
    shutil.copy(REPO / "scripts" / "logos-calendar", tmp_path / "scripts" / "logos-calendar")
    fake = tmp_path / venv / "bin" / "python"
    fake.parent.mkdir(parents=True)
    fake.write_text('#!/bin/sh\necho "venv python: $*"\n')
    fake.chmod(0o755)
    env = {k: v for k, v in os.environ.items() if k not in ("VIRTUAL_ENV", "PYTHONHOME", "PYTHONPATH")}
    out = subprocess.run([str(BASE_PYTHON), str(tmp_path / "scripts" / "logos-calendar"), "status"],
                         capture_output=True, text=True, env=env, timeout=30)
    assert out.stdout.strip() == f"venv python: {tmp_path / 'scripts' / 'logos-calendar'} status"
