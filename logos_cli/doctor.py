"""``logos doctor``: checks for running Logos, read-only.

Host checks here: Python version, Docker daemon reachable, OpenShell CLI present (and its
version), LOGOS_HOME writable, auth DB opens. The checks of the running Logos (sandboxes and
their policies, secrets, the daily fresh start, services, deploy, disk, backup) are in
:mod:`logos_cli.doctor_checks`. Each line says PASS, WARN, FAIL or SKIP, with a one-line fix
under a WARN or FAIL. ``--json`` prints the same for machines. Exit status 1 only on a FAIL.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
from typing import Callable, List, Optional, Tuple

from gateway.local_config import get_logos_home

MIN_PYTHON = (3, 11)
# OpenShell release the v2 infra targets (see infra/openshell/README.md).
EXPECTED_OPENSHELL = "0.1.8"

OK, WARN, FAIL, SKIP = "ok", "warn", "fail", "skip"
_COLORS = {OK: "\033[32m", WARN: "\033[33m", FAIL: "\033[31m"}

# (status, label, detail)
Result = Tuple[str, str, str]


def _run(cmd: List[str], timeout: float = 10.0) -> Tuple[Optional[int], str]:
    """Run *cmd*; return (returncode, combined output). returncode None on error."""
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return None, f"timed out after {timeout:.0f}s"
    except OSError as exc:
        return None, str(exc)
    return proc.returncode, ((proc.stdout or "") + (proc.stderr or "")).strip()


def check_python() -> Result:
    found = ".".join(str(p) for p in sys.version_info[:3])
    if sys.version_info[:2] >= MIN_PYTHON:
        return OK, "Python", found
    need = ".".join(str(p) for p in MIN_PYTHON)
    return FAIL, "Python", f"{found} (need {need} or later)"


def check_docker() -> Result:
    if not shutil.which("docker"):
        return FAIL, "Docker", "docker CLI not found on PATH"
    code, out = _run(["docker", "info", "--format", "{{.ServerVersion}}"])
    if code == 0 and out:
        return OK, "Docker", f"daemon reachable (server {out.splitlines()[-1]})"
    detail = out.splitlines()[-1] if out else "no output"
    return FAIL, "Docker", f"daemon not reachable: {detail}"


def check_openshell() -> Result:
    path = shutil.which("openshell")
    if not path:
        return FAIL, "OpenShell CLI", "openshell not found on PATH (see infra/openshell/README.md)"
    code, out = _run([path, "--version"])
    match = re.search(r"\d+\.\d+\.\d+", out or "")
    if code != 0 or not match:
        return WARN, "OpenShell CLI", f"{path} (could not read version)"
    version = match.group(0)
    if version != EXPECTED_OPENSHELL:
        return WARN, "OpenShell CLI", f"{version} at {path} (expected {EXPECTED_OPENSHELL})"
    return OK, "OpenShell CLI", f"{version} at {path}"


def check_logos_home() -> Result:
    """Writable, asked without writing (the doctor changes nothing)."""
    home = get_logos_home()
    if not home.exists():
        parent = next((p for p in home.parents if p.exists()), None)
        if parent is not None and parent.is_dir() and os.access(parent, os.W_OK | os.X_OK):
            return OK, "LOGOS_HOME", f"{home} not created yet (the gateway creates it)"
        return FAIL, "LOGOS_HOME", f"{home} does not exist and cannot be created"
    if not home.is_dir():
        return FAIL, "LOGOS_HOME", f"{home} is not a directory"
    if not os.access(home, os.W_OK | os.X_OK):
        return FAIL, "LOGOS_HOME", f"{home} is not writable"
    return OK, "LOGOS_HOME", f"{home} is writable"


def check_auth_db() -> Result:
    db_path = get_logos_home() / "auth.db"
    if not db_path.exists():
        return OK, "Auth DB", f"{db_path} not created yet (the gateway creates it on first start)"
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5)
        try:
            tables = conn.execute(
                "SELECT count(*) FROM sqlite_master WHERE type='table'"
            ).fetchone()[0]
        finally:
            conn.close()
    except sqlite3.Error as exc:
        return FAIL, "Auth DB", f"{db_path} does not open: {exc}"
    return OK, "Auth DB", f"{db_path} opens ({tables} tables)"


CHECKS: List[Callable[[], Result]] = [
    check_python,
    check_docker,
    check_openshell,
    check_logos_home,
    check_auth_db,
]

FIXES = {
    "Python": "install Python 3.11 or later",
    "Docker": "install Docker, or start it: sudo systemctl start docker",
    "OpenShell CLI": f"install OpenShell {EXPECTED_OPENSHELL} (infra/openshell/README.md)",
    "LOGOS_HOME": "check the owner and mode of LOGOS_HOME (default ~/.logos)",
    "Auth DB": "restore auth.db from the backup export (docs/backups.md)",
}

WORDS = {OK: "PASS", WARN: "WARN", FAIL: "FAIL", SKIP: "SKIP"}


def _normalise(result) -> Tuple[str, str, str, str]:
    """(status, label, detail, fix) from a 3- or 4-tuple."""
    status, label, detail = result[0], result[1], result[2]
    fix = result[3] if len(result) > 3 else ("" if status in (OK, SKIP) else FIXES.get(label, ""))
    return status, label, detail, fix


def _format(status: str, label: str, detail: str, fix: str = "") -> str:
    word = WORDS[status]
    if sys.stdout.isatty() and status in _COLORS:
        word = f"{_COLORS[status]}{word}\033[0m"
    line = f"  {word}  {label}: {detail}"
    if fix and status in (WARN, FAIL):
        line += f"\n        fix: {fix}"
    return line


def collect(host_only: bool = False) -> List[Tuple[str, Tuple[str, str, str, str]]]:
    """Every result as ``(section, (status, label, detail, fix))``."""
    results = []
    for check in CHECKS:
        try:
            got = check()
        except Exception as exc:              # a check that breaks is a failure, never a crash
            got = (FAIL, getattr(check, "__name__", "check"), f"check broke: {exc}")
        results.append(("Host", _normalise(got)))
    if host_only:
        return results
    from logos_cli import doctor_checks
    for section, result in doctor_checks.run_all(doctor_checks.make_context()):
        results.append((section, _normalise(result)))
    return results


def run_doctor(args=None) -> int:
    """Run all checks, print a report, return the process exit code (1 only when a check FAILs)."""
    as_json = bool(getattr(args, "json", False))
    results = collect(host_only=bool(getattr(args, "host_only", False)))
    failed = sum(1 for _, r in results if r[0] == FAIL)
    warned = sum(1 for _, r in results if r[0] == WARN)
    if as_json:
        print(json.dumps({
            "ok": not failed, "failed": failed, "warned": warned,
            "checks": [{"section": sec, "status": WORDS[st], "label": label, "detail": detail, "fix": fix}
                       for sec, (st, label, detail, fix) in results],
        }, indent=1))
        return 1 if failed else 0

    print("Logos doctor (read-only)")
    section = None
    for sec, result in results:
        if sec != section:
            print(f"\n{sec}")
            section = sec
        print(_format(*result))

    print()
    if failed:
        print(f"{failed} check(s) failed" + (f", {warned} warning(s)" if warned else ""))
        return 1
    if warned:
        print(f"All checks passed with {warned} warning(s)")
    else:
        print("All checks passed")
    return 0
