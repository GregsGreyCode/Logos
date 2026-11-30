"""May this machine go back to an earlier version? Not past a bigger change (Greg, 30 Nov).

Going back runs older code on data the newer code may already have changed: a database
migration, a stored file in a new format, an agent config hermes has migrated. The old code
cannot read those back, so the Updates screen never offers "Go back" across one, and
``scripts/logos-deploy --to`` refuses it (``--past-major`` overrides, at the shell only).

:func:`reasons` looks at everything between the target and the running version (both ways
round, so it does not matter which is newer). It is deliberately cautious: a false alarm
only hides a button; a miss can break a household's data. A bigger change is any of:

- a commit whose message says so: ``[major]``, ``[no-rollback]``, ``BREAKING`` or a
  conventional ``feat!:`` subject. This is how a change opts out on purpose (docs/updates.md);
- a database or state migration in the code: added lines with ``ALTER TABLE``, ``DROP TABLE``,
  ``RENAME TO/COLUMN``, ``PRAGMA user_version``, ``schema_flags`` or a new ``def migrate…``,
  or any file under a ``migrations/`` folder;
- a stored-format version that changes: a ``…_VERSION = n`` constant (``CONFIG_VERSION``,
  ``SCHEMA_VERSION``; not the MCP ``PROTOCOL_VERSION``) or a ``"version": n`` key in a
  stored file, moving to another number (or appearing at 2 or more);
- a new major version of Logos (pyproject.toml) or of the agent image's hermes (its ``FROM``
  tag; for 0.x the minor number counts as major).

Pure git, no fetch: the caller makes sure both commits are here.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

#: Words in a commit message that mark it as a change you cannot go back past.
MARKERS = re.compile(r"\[(?i:major|no-rollback)\]|\bBREAKING\b")       # BREAKING in capitals only
#: "feat!: ..." / "fix(db)!: ..." (Conventional Commits' breaking change).
BANG = re.compile(r"^\w+(\([^)]*\))?!:")
#: Lines that change a database's or a state file's shape.
MIGRATION = re.compile(r"\bALTER\s+TABLE\b|\bDROP\s+TABLE\b|\bRENAME\s+(TO|COLUMN)\b|PRAGMA\s+user_version|"
                       r"\bschema_flags\b|^\s*def\s+_?migrate", re.I)
#: In a new file only these count: a new store that drops and rebuilds its own tables (the vault's
#: search index) is not a reason, but a new file that alters an existing table or migrates is.
MIGRATION_NEW_FILE = re.compile(r"\bALTER\s+TABLE\b|\bRENAME\s+(TO|COLUMN)\b|\bschema_flags\b|^\s*def\s+_?migrate", re.I)
CONSTANT = re.compile(r"^\s*([A-Z][A-Z0-9_]*VERSION)\s*(?::\s*\w+\s*)?=\s*(\d+)\b")
KEY = re.compile(r"""["'](?:version|schema|_version|format_version|schema_version)["']\s*:\s*(\d+)\b""")
NOT_DATA = {"PROTOCOL_VERSION"}           # the MCP protocol date: not stored data
CODE = ("*.py", "*.sql", "*.sh", "scripts/*")
SKIP = (":!tests", ":!docs", ":!evals")
DOCKERFILE = "infra/agent-image/Dockerfile"
FROM_TAG = re.compile(r"^FROM\s+\S+?:v?(\d+)\.(\d+)", re.M)
PYPROJECT_VERSION = re.compile(r'^version\s*=\s*"(\d+)\.', re.M)

LIMIT = 4          # reasons kept: the first is shown, the rest only make the hover longer


def _git(repo: Path, *args: str) -> str:
    r = subprocess.run(["git", *args], cwd=repo, text=True, capture_output=True)
    if r.returncode != 0:
        raise RuntimeError((r.stderr or r.stdout or f"git {args[0]} failed").strip())
    return r.stdout


def _show(repo: Path, sha: str, path: str) -> str:
    r = subprocess.run(["git", "show", f"{sha}:{path}"], cwd=repo, text=True, capture_output=True)
    return r.stdout if r.returncode == 0 else ""


def _span(repo: Path, a: str, b: str) -> Tuple[str, str]:
    """(older, newer) of two commits; when neither contains the other, as given."""
    if subprocess.run(["git", "merge-base", "--is-ancestor", b, a], cwd=repo).returncode == 0:
        return b, a
    return a, b


def _marked_commits(repo: Path, old: str, new: str) -> List[str]:
    out = []
    for rec in _git(repo, "log", "--no-decorate", "--format=%h%x1f%s%x1f%b%x1e", f"{old}..{new}").split("\x1e"):
        rec = rec.strip()
        if not rec:
            continue
        sha, subject, body = (rec.split("\x1f") + ["", ""])[:3]
        if MARKERS.search(subject) or MARKERS.search(body) or BANG.match(subject):
            out.append(f"{sha} {subject.strip()[:80]}")
    return out


def _diff_lines(repo: Path, old: str, new: str) -> Dict[str, Tuple[List[str], List[str], bool]]:
    """{path: (added lines, removed lines, new file)} for code files, going from old to new."""
    text = _git(repo, "diff", "-U0", "--no-color", "--no-ext-diff", old, new, "--", *CODE, *SKIP)
    files: Dict[str, Tuple[List[str], List[str], bool]] = {}
    cur: Optional[str] = None
    created = False
    for line in text.splitlines():
        if line.startswith("diff --git "):
            cur, created = None, False
        elif line.startswith("--- "):
            created = line == "--- /dev/null"
        elif line.startswith("+++ "):
            cur = line[6:] if line.startswith("+++ b/") else None
            if cur is not None:
                files.setdefault(cur, ([], [], created))
        elif cur is not None and line.startswith("+"):
            files[cur][0].append(line[1:])
        elif cur is not None and line.startswith("-"):
            files[cur][1].append(line[1:])
    return files


def _versions(lines: List[str]) -> Set[Tuple[str, int]]:
    out = set()
    for l in lines:
        m = CONSTANT.match(l)
        if m and m.group(1) not in NOT_DATA:
            out.add((m.group(1), int(m.group(2))))
        for v in KEY.findall(l):
            out.add(("version", int(v)))
    return out


def _major(text: str, pattern: re.Pattern) -> Optional[Tuple[int, ...]]:
    m = pattern.search(text or "")
    return tuple(int(g) for g in m.groups()) if m else None


def reasons(repo: Path, target: str, running: str) -> List[str]:
    """Why this machine cannot go from ``running`` to ``target``: short plain lines, [] when it can."""
    repo = Path(repo)
    if not target or not running or target == running:
        return []
    old, new = _span(repo, target, running)
    found: List[str] = []

    for c in _marked_commits(repo, old, new):
        found.append(f"{c} (marked as a bigger change)")

    # Logos's own major version, and the agent image's hermes.
    a, b = _major(_show(repo, old, "pyproject.toml"), PYPROJECT_VERSION), _major(_show(repo, new, "pyproject.toml"), PYPROJECT_VERSION)
    if a and b and a != b:
        found.append(f"Logos {a[0]}.x to {b[0]}.x")
    a, b = _major(_show(repo, old, DOCKERFILE), FROM_TAG), _major(_show(repo, new, DOCKERFILE), FROM_TAG)
    if a and b and (a[0] != b[0] or (a[0] == 0 and a[1] != b[1])):
        found.append(f"the agent image moves from hermes v{a[0]}.{a[1]} to v{b[0]}.{b[1]}")

    for path, (added, removed, created) in sorted(_diff_lines(repo, old, new).items()):
        if "migrations/" in f"/{path}":
            found.append(f"a migration in {path}")
            continue
        if any((MIGRATION_NEW_FILE if created else MIGRATION).search(l) for l in added):
            found.append(f"a database change in {path}")
            continue
        was, now = _versions(removed), _versions(added)
        was_n = {n for n, _ in was}
        bumped = sorted({n for n, v in now - was if n in was_n or v >= 2})
        if bumped:
            found.append(f"a stored format changes ({', '.join(bumped)} in {path})")
    # A migrations/ file that was removed (or is not code) still counts.
    for path in _git(repo, "diff", "--name-only", old, new).splitlines():
        if "migrations/" in f"/{path}" and not any(path in r for r in found):
            found.append(f"a migration in {path}")
    return found[:LIMIT] + ([f"and {len(found) - LIMIT} more"] if len(found) > LIMIT else [])


def summary(found: List[str]) -> str:
    """The one line the Updates screen shows: "Can't go back past a bigger change: …"."""
    return f"Can't go back past a bigger change: {found[0]}" if found else ""
