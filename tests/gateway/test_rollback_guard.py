"""Going back to an earlier version, never past a bigger change (Greg, 30 Nov): gateway/rollback_guard.py on
made-up git histories, logos-deploy's plan and refusal, and the Updates API's refusal."""
import asyncio
import importlib.machinery
import importlib.util
import json
import subprocess
from pathlib import Path

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import dashboard_api, rollback_guard, updates

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "logos-deploy"


class Repo:
    """A throwaway git repository on branch v2, one commit per step."""

    def __init__(self, path: Path):
        self.path = path
        path.mkdir()
        self.git("init", "-q", "-b", "v2")
        self.git("config", "user.email", "t@example.org")
        self.git("config", "user.name", "t")
        self.commit("start", {"pyproject.toml": '[project]\nname = "logos"\nversion = "1.0.20"\n',
                              "infra/agent-image/Dockerfile": "FROM example/hermes-agent:v0.23.1@sha256:abc\n",
                              "gateway/store.py": 'def load():\n    return {"version": 1, "items": []}\n',
                              "gateway/db.py": 'SCHEMA = "CREATE TABLE IF NOT EXISTS t (a TEXT)"\n'})

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.path, check=True, capture_output=True, text=True).stdout.strip()

    def commit(self, message, files=None):
        for name, text in (files or {}).items():
            f = self.path / name
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(text)
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", message)
        return self.git("rev-parse", "HEAD")


@pytest.fixture
def repo(tmp_path):
    return Repo(tmp_path / "repo")


def why(repo, target, running):
    return rollback_guard.reasons(repo.path, target, running)


def test_ordinary_changes_can_be_gone_back_past(repo):
    base = repo.git("rev-parse", "HEAD")
    repo.commit("Calendar: a calmer week view", {"gateway/ui/calendar.js": "x\n", "gateway/calendar.py": "A = 1\n"})
    repo.commit("docs: mention ALTER TABLE in the guide", {"docs/guide.md": "ALTER TABLE x\n"})   # docs never count
    repo.commit("tests: a DROP TABLE fixture", {"tests/test_x.py": 'q = "DROP TABLE t"\n'})          # nor tests
    repo.commit("A new store of its own", {"gateway/new_index.py": 'V = 1\nX = "DROP TABLE IF EXISTS words; PRAGMA user_version"\n'})
    repo.commit("Logos 1.0.21", {"pyproject.toml": '[project]\nname = "logos"\nversion = "1.0.21"\n'})
    repo.commit("hermes v0.23.2", {"infra/agent-image/Dockerfile": "FROM example/hermes-agent:v0.23.2@sha256:def\n"})
    head = repo.git("rev-parse", "HEAD")
    assert why(repo, base, head) == []
    assert why(repo, head, head) == []


@pytest.mark.parametrize("message", ["Notes: new layout [major]", "Mail store [no-rollback]", "feat!: new vault layout",
                                     "fix(db)!: rename a column", "Change the queue\n\nBREAKING CHANGE: the queue file moves"])
def test_a_commit_marked_as_a_bigger_change(repo, message):
    base = repo.git("rev-parse", "HEAD")
    sha = repo.commit(message)
    repo.commit("something after it")
    found = why(repo, base, repo.git("rev-parse", "HEAD"))
    assert len(found) == 1 and found[0].startswith(sha[:7]) and "marked as a bigger change" in found[0]
    # ...but going back to after it is fine
    assert why(repo, sha, repo.git("rev-parse", "HEAD")) == []


@pytest.mark.parametrize("line", ['db.execute("ALTER TABLE t ADD COLUMN b TEXT")', 'db.execute("ALTER TABLE t RENAME TO t_v1")',
                                  'db.execute("DROP TABLE t")', "db.execute('PRAGMA user_version=2')",
                                  'c.execute("INSERT INTO schema_flags VALUES (?, ?)", ("x_v1", "1"))', "def _migrate_x_v1(conn):"])
def test_a_database_migration(repo, line):
    base = repo.git("rev-parse", "HEAD")
    repo.commit("Store the colour", {"gateway/db.py": f'SCHEMA = "CREATE TABLE IF NOT EXISTS t (a TEXT)"\n{line}\n'})
    found = why(repo, base, repo.git("rev-parse", "HEAD"))
    assert found == ["a database change in gateway/db.py"]


def test_a_new_file_that_migrates_existing_data(repo):
    base = repo.git("rev-parse", "HEAD")
    repo.commit("Move notes", {"gateway/move_notes.py": "def migrate(conn):\n    conn.execute('ALTER TABLE notes ADD COLUMN x')\n"})
    assert why(repo, base, repo.git("rev-parse", "HEAD")) == ["a database change in gateway/move_notes.py"]


def test_a_migrations_folder(repo):
    base = repo.git("rev-parse", "HEAD")
    repo.commit("Notes table", {"gateway/migrations/0002_notes.txt": "anything\n"})
    assert why(repo, base, repo.git("rev-parse", "HEAD")) == ["a migration in gateway/migrations/0002_notes.txt"]


def test_a_stored_format_version_bump(repo):
    base = repo.git("rev-parse", "HEAD")
    repo.commit("Store items by day", {"gateway/store.py": 'def load():\n    return {"version": 2, "days": {}}\n'})
    assert why(repo, base, repo.git("rev-parse", "HEAD")) == ["a stored format changes (version in gateway/store.py)"]


def test_a_version_constant_bump_but_not_the_mcp_protocol(repo):
    base = repo.git("rev-parse", "HEAD")
    repo.commit("MCP protocol", {"gateway/svc.py": 'PROTOCOL_VERSION = "2025-06-18"\n'})
    repo.commit("MCP protocol again", {"gateway/svc.py": 'PROTOCOL_VERSION = "2026-01-01"\n'})
    mid = repo.git("rev-parse", "HEAD")
    assert why(repo, base, mid) == []
    repo.commit("hermes config", {"gateway/runtime.py": "CONFIG_VERSION = 53\n"})
    after_new = repo.git("rev-parse", "HEAD")
    assert why(repo, mid, after_new) == ["a stored format changes (CONFIG_VERSION in gateway/runtime.py)"]  # new at 53 (>= 2)
    repo.commit("hermes config 54", {"gateway/runtime.py": "CONFIG_VERSION = 54\n"})
    assert why(repo, after_new, repo.git("rev-parse", "HEAD")) == ["a stored format changes (CONFIG_VERSION in gateway/runtime.py)"]


def test_major_versions_of_logos_and_of_the_agent_image(repo):
    base = repo.git("rev-parse", "HEAD")
    repo.commit("Logos 2", {"pyproject.toml": '[project]\nname = "logos"\nversion = "2.0.0"\n'})
    assert why(repo, base, repo.git("rev-parse", "HEAD")) == ["Logos 1.x to 2.x"]
    mid = repo.git("rev-parse", "HEAD")
    repo.commit("hermes v0.24", {"infra/agent-image/Dockerfile": "FROM example/hermes-agent:v0.24.0@sha256:fed\n"})
    assert why(repo, mid, repo.git("rev-parse", "HEAD")) == ["the agent image moves from hermes v0.23 to v0.24"]


def test_the_list_is_kept_short_and_the_summary_reads_plainly(repo):
    base = repo.git("rev-parse", "HEAD")
    for i in range(6):
        repo.commit(f"step {i} [major]")
    found = why(repo, base, repo.git("rev-parse", "HEAD"))
    assert len(found) == rollback_guard.LIMIT + 1 and found[-1] == "and 2 more"
    assert rollback_guard.summary(found).startswith("Can't go back past a bigger change: ")
    assert rollback_guard.summary([]) == ""


# --- logos-deploy: the plan says so, and --to refuses ---------------------------------------------------

@pytest.fixture
def deploy():
    loader = importlib.machinery.SourceFileLoader("logos_deploy_guard", str(SCRIPT))
    spec = importlib.util.spec_from_loader("logos_deploy_guard", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def _origin(repo, monkeypatch, deploy):
    repo.git("update-ref", "refs/remotes/origin/v2", "HEAD")
    monkeypatch.setattr(deploy, "REPO", repo.path)
    monkeypatch.setattr(deploy, "running_agents", lambda rt: [])
    real_git = deploy.git
    monkeypatch.setattr(deploy, "git", lambda *a, **k: "" if a[:1] == ("fetch",) else real_git(*a, **k))
    # rollback_guard() loads the module from REPO; the fixture repo has none, so use this checkout's.
    monkeypatch.setattr(deploy, "rollback_guard", lambda: rollback_guard)


def test_the_plan_carries_the_guard_and_the_deploy_refuses(repo, deploy, monkeypatch, tmp_path, capsys):
    base = repo.git("rev-parse", "HEAD")
    ok_target = repo.commit("Calendar tweak", {"gateway/cal.py": "A = 2\n"})
    repo.commit("Store items by day", {"gateway/store.py": 'def load():\n    return {"version": 2}\n'})
    _origin(repo, monkeypatch, deploy)
    plan = deploy.prepare(None, ok_target)
    assert plan["backwards"] and plan["guard"] == ["a stored format changes (version in gateway/store.py)"]
    plan = deploy.prepare(None, base)
    assert plan["guard"]
    # forwards is never guarded
    repo.git("reset", "-q", "--hard", base)
    assert deploy.prepare(None, None)["guard"] == [] and not deploy.prepare(None, None)["backwards"]
    repo.git("reset", "-q", "--hard", "origin/v2")
    # --to past it: refused before anything moves, and the status says why
    monkeypatch.setattr(deploy, "STATUS", tmp_path / "status.json")
    monkeypatch.setattr(deploy, "STATE_DIR", tmp_path)
    monkeypatch.setattr(deploy, "runtime", lambda: None)
    monkeypatch.setattr(deploy, "deploy", lambda *a, **k: pytest.fail("must not deploy past a bigger change"))
    head = repo.git("rev-parse", "HEAD")
    with pytest.raises(SystemExit) as e:
        deploy.main(["--yes", "--to", ok_target])
    assert "bigger change" in str(e.value) and repo.git("rev-parse", "HEAD") == head
    assert json.loads((tmp_path / "status.json").read_text())["state"] == "failed"
    # --dry-run shows the plan and why, and exits cleanly
    assert deploy.main(["--dry-run", "--to", ok_target]) == 0
    assert "--past-major" in capsys.readouterr().out


# --- the Updates API -------------------------------------------------------------------------------------

class Db:
    def get_user_by_id(self, uid):
        return {"username": uid}


def api(monkeypatch, steps):
    monkeypatch.setattr(dashboard_api, "auth_db", Db())

    async def flow():
        role = {"v": "admin"}

        @web.middleware
        async def as_user(request, handler):
            request["current_user"] = {"sub": "greg", "role": role["v"]}
            return await handler(request)

        app = web.Application(middlewares=[as_user])
        updates.register(app)
        out = []
        async with TestClient(TestServer(app)) as client:
            client.session.cookie_jar.update_cookies({"csrf_token": "t"})
            for method, path, who, body in steps:
                role["v"] = who
                r = await client.request(method, path, json=body, headers={"X-CSRF-Token": "t"})
                out.append((r.status, await r.json()))
        return out
    return asyncio.run(flow())


PLAN = {"before": "b" * 40, "after": "a" * 40, "backwards": True, "guard": [],
        "commits": [{"sha": "ccccccc", "subject": "Undo: feat(ui): a calmer week"}],
        "plan": {"dashboard": True, "agents": ["household"]}, "steps": ["Restart the dashboard (a few seconds)"]}


def _fake(monkeypatch, plan):
    started = []
    monkeypatch.setattr(updates, "unit_active", lambda: False)
    monkeypatch.setattr(updates, "check_plan", lambda to=None: json.loads(json.dumps(plan)))

    def run(argv, timeout=60):
        started.append(argv)
        return subprocess.CompletedProcess(argv, 0, "", "")
    monkeypatch.setattr(updates, "_run", run)
    return started


def test_going_back_starts_logos_deploy_with_the_checked_commit(monkeypatch):
    started = _fake(monkeypatch, PLAN)
    (sheet, post), = [api(monkeypatch, [("GET", "/api/v2/updates/back?to=aaaaaaa", "admin", None),
                                        ("POST", "/api/v2/updates", "admin", {"to": "aaaaaaa"})])]
    assert sheet[0] == 200 and sheet[1]["commits"][0]["title"] == "A calmer week" and sheet[1]["commits"][0]["undo"]
    assert post == (200, {"started": True})
    assert started[-1][-3:] == ["--yes", "--to", "a" * 40]        # the full id logos-deploy checked


def test_the_post_refuses_a_target_past_a_bigger_change(monkeypatch):
    started = _fake(monkeypatch, {**PLAN, "guard": ["a database change in gateway/db.py"]})
    sheet, post = api(monkeypatch, [("GET", "/api/v2/updates/back?to=aaaaaaa", "admin", None),
                                    ("POST", "/api/v2/updates", "admin", {"to": "aaaaaaa"})])
    assert sheet[1]["refused"] == "Can't go back past a bigger change: a database change in gateway/db.py"
    assert post[0] == 409 and post[1]["error"].startswith("Can't go back past a bigger change")
    assert started == []


def test_the_post_refuses_what_is_not_an_earlier_version(monkeypatch):
    started = _fake(monkeypatch, {**PLAN, "backwards": False})
    out = api(monkeypatch, [("POST", "/api/v2/updates", "admin", {"to": "aaaaaaa"}),
                            ("POST", "/api/v2/updates", "admin", {"to": "HEAD~1; rm -rf /"}),
                            ("POST", "/api/v2/updates", "admin", {"to": 5}),
                            ("POST", "/api/v2/updates", "user", {"to": "aaaaaaa"}),
                            ("GET", "/api/v2/updates/back?to=aaaaaaa", "user", None)])
    assert out[0] == (409, {"error": "That is not an earlier version of what is running."})
    assert out[1] == (409, {"error": "That is not a version Logos knows."})
    assert out[2][0] == 400
    assert out[3][0] == 403 and out[4][0] == 403
    assert started == []


def test_update_now_without_a_target_is_unchanged(monkeypatch):
    started = _fake(monkeypatch, PLAN)
    assert api(monkeypatch, [("POST", "/api/v2/updates", "admin", None)]) == [(200, {"started": True})]
    assert started[-1][-1] == "--yes"


def test_the_screen_is_told_which_versions_it_may_go_back_to(repo, monkeypatch):
    base = repo.git("rev-parse", "HEAD")
    mid = repo.commit("Store items by day", {"gateway/store.py": 'def load():\n    return {"version": 2}\n'})
    newer = repo.commit("Calendar tweak", {"gateway/cal.py": "A = 2\n"})
    head = repo.commit("Lists tweak", {"gateway/lists.py": "A = 3\n"})
    monkeypatch.setattr(updates, "REPO", repo.path)
    history = [{"after": head[:7]}, {"after": newer[:7]}, {"after": mid[:7]}, {"after": "1234567"}]
    cache = {}
    out = updates.back_options(history, {"before": base[:7]}, cache)
    assert head[:7] not in out and "1234567" not in out           # running now / not a commit here
    assert out[newer[:7]] == {"ok": True} and out[mid[:7]] == {"ok": True}
    assert out[base[:7]]["ok"] is False and out[base[:7]]["reason"].startswith("Can't go back past a bigger change: a stored format")
    monkeypatch.setattr(rollback_guard, "reasons", lambda *a: pytest.fail("cached"))
    assert updates.back_options(history, {"before": base[:7]}, cache) == out
