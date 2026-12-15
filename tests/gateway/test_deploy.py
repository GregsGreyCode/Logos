"""scripts/logos-deploy planning and the Updates screen's API."""
import importlib.machinery
import importlib.util
import json
from pathlib import Path

import pytest

from gateway import updates

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "logos-deploy"


@pytest.fixture(scope="module")
def deploy():
    loader = importlib.machinery.SourceFileLoader("logos_deploy", str(SCRIPT))
    spec = importlib.util.spec_from_loader("logos_deploy", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


RUNNING = ["bela", "gary", "household"]


def test_dashboard_only_change_restarts_only_the_dashboard(deploy):
    p = deploy.plan(["gateway/ui/chat.js", "gateway/agent_chat.py"], RUNNING)
    assert p == {"package": False, "image": False, "units": False, "dashboard": True, "agents": []}


def test_one_agent_definition_recreates_only_that_agent(deploy):
    assert deploy.plan(["agents/gary.yaml"], RUNNING)["agents"] == ["gary"]


def test_agents_that_are_not_running_here_are_never_started(deploy):
    p = deploy.plan(["agents/dev.yaml", "agents/bench.yaml", "souls/general/soul.md"], RUNNING)
    assert p["agents"] == RUNNING                 # souls/ hits every RUNNING agent, not dev or bench


def test_image_and_runtime_changes_recreate_every_running_agent(deploy):
    p = deploy.plan(["infra/agent-image/Dockerfile"], RUNNING)
    assert p["image"] and p["agents"] == RUNNING and not p["dashboard"]
    assert deploy.plan(["gateway/agent_runtime.py"], RUNNING)["agents"] == RUNNING
    # A hermes plugin alone (#127 on 20 Nov was deployed without reaching the agents).
    p = deploy.plan(["infra/agent-plugins/logos-waitlist/__init__.py"], RUNNING)
    assert p["agents"] == RUNNING and not p["image"]


def test_package_change_reinstalls_and_restarts_the_dashboard(deploy):
    p = deploy.plan(["pyproject.toml"], RUNNING)
    assert p["package"] and p["dashboard"]


def test_docs_change_restarts_nothing(deploy):
    p = deploy.plan(["docs/model-gateway.md", "README.md"], RUNNING)
    assert p == {"package": False, "image": False, "units": False, "dashboard": False, "agents": []}
    assert deploy.describe(p) == ["Update the model gateway, noticeboard, voice, calendar, web reader, house, Matrix, mail and the other services where they changed",
                                 "Refresh the agents' copy of the models.dev catalogue"]


def test_unit_changes_update_installed_units(deploy):
    p = deploy.plan(["infra/systemd/logos-backup-export.timer"], RUNNING)
    assert p["units"] and not p["dashboard"]
    p = deploy.plan(["infra/systemd/logos-gateway.service"], RUNNING)
    assert p["units"] and p["dashboard"]                 # the new unit takes effect on restart
    assert deploy.describe(p)[:2] == ["Update the installed systemd units", "Restart the dashboard (a few seconds)"]


def test_install_units_rewrites_only_installed_units_that_differ(deploy, tmp_path):
    repo, units = tmp_path / "repo", tmp_path / "units"
    (repo / "infra" / "systemd").mkdir(parents=True)
    units.mkdir()
    (repo / "infra/systemd/a.service").write_text("ExecStart=@REPO@/run\n")
    (repo / "infra/systemd/b.timer").write_text("OnCalendar=daily\n")
    (repo / "infra/systemd/new.service").write_text("x\n")       # not installed here: left alone
    (repo / "infra/systemd/README.md").write_text("not a unit\n")
    (units / "a.service").write_text("ExecStart=/old/run\n")
    (units / "b.timer").write_text("OnCalendar=daily\n")
    assert deploy.install_units(units, repo) == ["a.service"]
    assert (units / "a.service").read_text() == f"ExecStart={repo}/run\n"
    assert not (units / "new.service").exists()
    assert deploy.install_units(units, repo) == []


def test_the_gateway_unit_has_no_ordering_cycle():
    unit = (SCRIPT.parent.parent / "infra/systemd/logos-gateway.service").read_text()
    after = [l for l in unit.splitlines() if l.startswith("After=")]
    assert not any("openshell-gateway" in l for l in after)


def test_the_button_runs_outside_the_dashboard_service():
    argv = updates.start_argv()
    assert argv[:2] == ["systemd-run", "--user"] and f"--unit={updates.UNIT}" in argv
    assert argv[-2:] == [str(updates.SCRIPT), "--yes"]
    assert any(a.startswith("--property=StandardOutput=truncate:") for a in argv)


def test_status_and_output_are_read_back(tmp_path, monkeypatch):
    monkeypatch.setattr(updates, "STATUS", tmp_path / "s.json")
    monkeypatch.setattr(updates, "OUTPUT", tmp_path / "o.txt")
    assert updates.read_status() is None and updates.read_output() == []
    (tmp_path / "s.json").write_text(json.dumps({"state": "done"}))
    (tmp_path / "o.txt").write_text("\n".join(str(i) for i in range(500)))
    assert updates.read_status() == {"state": "done"}
    out = updates.read_output()
    assert len(out) == updates.OUTPUT_LINES and out[-1] == "499"


def test_start_refuses_while_an_update_runs(monkeypatch):
    monkeypatch.setattr(updates, "unit_active", lambda: True)
    monkeypatch.setattr(updates, "_run", lambda *a, **k: pytest.fail("must not start a second update"))
    assert "already running" in updates.start()


def _repo(tmp_path):
    import subprocess
    repo = tmp_path / "repo"
    repo.mkdir()
    run = lambda *a: subprocess.run(["git", *a], cwd=repo, check=True, capture_output=True, text=True).stdout.strip()
    run("init", "-q", "-b", "v2")
    run("config", "user.email", "t@example.org"); run("config", "user.name", "t")
    shas = []
    for i in range(3):
        (repo / "f.txt").write_text(str(i))
        run("add", "f.txt"); run("commit", "-q", "-m", f"c{i}")
        shas.append(run("rev-parse", "HEAD"))
    run("update-ref", "refs/remotes/origin/v2", shas[2])
    run("checkout", "-q", "-b", "other", shas[0])
    (repo / "f.txt").write_text("x"); run("commit", "-qam", "off v2")
    stray = run("rev-parse", "HEAD")
    run("checkout", "-q", "v2")
    return repo, shas, stray


def test_resolve_target_accepts_only_commits_of_v2(deploy, tmp_path, monkeypatch):
    repo, shas, stray = _repo(tmp_path)
    monkeypatch.setattr(deploy, "REPO", repo)
    assert deploy.resolve_target(shas[1][:7]) == shas[1]
    with pytest.raises(deploy.Refused, match="not part of origin/v2"):
        deploy.resolve_target(stray)
    with pytest.raises(deploy.Refused, match="not a commit"):
        deploy.resolve_target("nonsense")


def test_follows_main_or_v2_and_refuses_any_other_branch(deploy, tmp_path, monkeypatch):
    import subprocess
    repo, shas, _stray = _repo(tmp_path)
    monkeypatch.setattr(deploy, "REPO", repo)
    subprocess.run(["git", "checkout", "-q", "other"], cwd=repo, check=True)
    with pytest.raises(deploy.Refused, match="updates run from main or v2"):
        deploy.prepare(None)
    # A checkout of main: --to is checked against origin/main.
    subprocess.run(["git", "update-ref", "refs/remotes/origin/main", shas[1]], cwd=repo, check=True)
    monkeypatch.setattr(deploy, "BRANCH", "main")
    assert deploy.resolve_target(shas[0][:7]) == shas[0]
    with pytest.raises(deploy.Refused, match="not part of origin/main"):
        deploy.resolve_target(shas[2])


def test_an_agent_definition_leaving_git_is_kept_on_this_machine(deploy, tmp_path, monkeypatch):
    import subprocess
    repo = tmp_path / "repo"
    (repo / "agents").mkdir(parents=True)
    run = lambda *a: subprocess.run(["git", *a], cwd=repo, check=True, capture_output=True, text=True).stdout.strip()
    run("init", "-q", "-b", "v2"); run("config", "user.email", "t@example.org"); run("config", "user.name", "t")
    (repo / "agents" / "alex.yaml").write_text("name: alex\n")
    (repo / "agents" / "household.yaml").write_text("name: household\n")
    run("add", "."); run("commit", "-qm", "both")
    before = run("rev-parse", "HEAD")
    run("rm", "-q", "--cached", "agents/alex.yaml"); run("commit", "-qm", "alex leaves git")
    after = run("rev-parse", "HEAD")
    monkeypatch.setattr(deploy, "REPO", repo)
    # Forwards: alex.yaml is kept, word for word, and not counted as a change to the agent.
    keep, clear = deploy.kept_definitions(before, after)
    assert keep == {"agents/alex.yaml": "name: alex\n"} and clear == []
    # Back again: the identical untracked copy is cleared so git can restore it...
    keep, clear = deploy.kept_definitions(after, before)
    assert keep == {} and clear == ["agents/alex.yaml"]
    # ...but a copy that was changed here is never overwritten.
    (repo / "agents" / "alex.yaml").write_text("name: alex\nchanged: true\n")
    with pytest.raises(deploy.Refused, match="differs"):
        deploy.kept_definitions(after, before)


def test_an_agent_definition_that_git_calls_renamed_is_kept_too(deploy, tmp_path, monkeypatch):
    # 12 Dec: a person's agent taken out of git while a near copy went in as agents/examples/person.yaml was
    # listed as a rename, not a deletion, and was not kept (the agent still loaded from its private copy).
    import subprocess
    repo = tmp_path / "repo"
    (repo / "agents").mkdir(parents=True)
    run = lambda *a: subprocess.run(["git", *a], cwd=repo, check=True, capture_output=True, text=True).stdout.strip()
    run("init", "-q", "-b", "v2"); run("config", "user.email", "t@example.org"); run("config", "user.name", "t")
    text = "name: alex\n" + "".join(f"line{i}: {i}\n" for i in range(40))
    (repo / "agents" / "alex.yaml").write_text(text)
    run("add", "."); run("commit", "-qm", "alex")
    before = run("rev-parse", "HEAD")
    (repo / "agents" / "examples").mkdir()
    run("mv", "agents/alex.yaml", "agents/examples/person.yaml"); run("commit", "-qm", "an example instead")
    after = run("rev-parse", "HEAD")
    (repo / "agents" / "alex.yaml").write_text(text)     # still here before the move, as on the machine
    monkeypatch.setattr(deploy, "REPO", repo)
    keep, clear = deploy.kept_definitions(before, after)
    assert keep == {"agents/alex.yaml": text} and clear == []


def test_previous_is_where_the_last_deploy_started(deploy, tmp_path, monkeypatch):
    repo, shas, _ = _repo(tmp_path)
    monkeypatch.setattr(deploy, "REPO", repo)
    log = tmp_path / "deploy.log"
    monkeypatch.setattr(deploy, "LOG", log)
    with pytest.raises(deploy.Refused, match="No deploy"):
        deploy.resolve_target("previous")
    log.write_text(f"2026-11-18T10:00:00Z {shas[0][:7]} -> {shas[1][:7]} x\n"
                   f"2026-11-19T10:00:00Z {shas[1][:7]} -> {shas[2][:7]} y\n")
    assert deploy.resolve_target("previous") == shas[1]


def test_each_step_is_reported_as_it_starts(deploy, tmp_path, monkeypatch):
    """The Updates screen ticks the steps off from deploy-status.json's ``step`` (30 Nov)."""
    class RT:
        def up(self, n, reason=""): return 0
    for name, fake in {"git": lambda *a, **k: "", "runtime": RT, "sh": lambda *a, **k: "",
                       "update_services": lambda rt: None, "refresh_models_catalogue": lambda: None,
                       "health": lambda *a: True, "dashboard_port": lambda: 1, "images_for": lambda *a: ["img"],
                       "install_units": lambda: []}.items():
        monkeypatch.setattr(deploy, name, fake)
    monkeypatch.setattr(deploy, "LOG", tmp_path / "deploy.log")
    p = {"package": False, "image": True, "units": False, "dashboard": True, "agents": ["gary", "household"]}
    info = {"plan": p, "before": "a" * 40, "after": "b" * 40, "running": ["gary", "household"], "steps": deploy.describe(p)}
    seen = []
    assert deploy.deploy(info, progress=seen.append)
    assert seen == list(range(len(info["steps"]) + 1))      # every step in order, then the health checks
    assert info["steps"][seen[-2]].startswith("Recreate agent household")


def test_history_newest_first_with_the_old_log_as_fallback(tmp_path, monkeypatch):
    monkeypatch.setattr(updates, "HISTORY", tmp_path / "h.jsonl")
    monkeypatch.setattr(updates, "DEPLOY_LOG", tmp_path / "deploy.log")
    assert updates.read_history() == []
    (tmp_path / "deploy.log").write_text("2026-11-18T10:00:00Z 1111111 -> 2222222 Restart the dashboard\nnoise\n"
                                         "2026-11-19T10:00:00Z 2222222 -> 3333333 x\n")
    h = updates.read_history()
    assert [r["after"] for r in h] == ["3333333", "2222222"] and h[0]["state"] is None
    rows = [{"state": "done", "finished": f"2026-11-2{i}T10:00:00Z", "before": str(i), "after": str(i + 1)} for i in range(7)]
    (tmp_path / "h.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\nnot json\n")
    h = updates.read_history()
    assert len(h) == updates.HISTORY_SHOWN and h[0]["after"] == "7" and h[0]["state"] == "done"


def test_commit_titles_in_plain_words():
    plan = updates.with_titles({"commits": [{"sha": "abc1234", "subject": "feat(ui): calmer Updates screen"},
                                            {"sha": "def5678", "subject": "Lists board"}]})
    assert [c["title"] for c in plan["commits"]] == ["Calmer Updates screen", "Lists board"]


def test_finished_deploys_are_remembered(deploy, tmp_path, monkeypatch):
    monkeypatch.setattr(deploy, "HISTORY", tmp_path / "h.jsonl")
    deploy.remember(state="done", started="s", finished="f", before="a", after="b", steps=["x"])
    assert json.loads((tmp_path / "h.jsonl").read_text()) == {"state": "done", "started": "s", "finished": "f", "before": "a", "after": "b"}


def test_the_install_line_in_each_unit_survives_its_own_sed():
    """12 Dec: `sed "s#@REPO@#$PWD#g"` in a unit's header rewrote its own pattern in the installed copy."""
    import re
    for unit in sorted((Path(__file__).resolve().parents[2] / "infra" / "systemd").glob("*.service")):
        for line in unit.read_text().splitlines():
            if line.startswith("#"):
                assert "@REPO@" not in line, f"{unit.name}: {line}"
        installed = re.sub("@REPO@", "/srv/logos", unit.read_text())
        assert "@REPO[@]" in installed or "sed" not in unit.read_text(), unit.name
