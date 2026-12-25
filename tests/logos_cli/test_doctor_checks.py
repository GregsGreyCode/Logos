"""Tests for the checks of a running Logos in ``logos doctor`` (F17, S7.3, F16, services).

Everything outside runs through a fake runner that also asserts every command is read-only."""

import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

from gateway import agent_runtime as ar
import logos_cli.doctor as doctor
import logos_cli.doctor_checks as dc

REPO = Path(__file__).resolve().parents[2]
SECRET = "s3cret-value-that-must-never-show"
NOW = 1_764_500_000.0          # a fixed clock


class FakeRunner:
    """Answers commands from ``answer(argv) -> (code, stdout, stderr)``; refuses anything not read-only."""

    def __init__(self, answer=None, http=None):
        self.answer = answer or (lambda argv: (0, "", ""))
        self.http_answer = http or {}
        self.calls = []

    def run(self, argv, *, input=None, text=True):
        argv = [str(a) for a in argv]
        assert dc.read_only(argv), f"not read-only: {argv}"
        self.calls.append(argv)
        if argv[0] == "openshell-prover" and self.answer(argv) is None:
            raise FileNotFoundError("openshell-prover")
        code, out, err = self.answer(argv)
        return ar.Completed(code, out, err)

    def http(self, url, *, data=None, headers=None, timeout=10, method=None):
        assert data is None and (method or "GET") == "GET"
        got = self.http_answer.get(url)
        if got is None or isinstance(got, Exception):
            raise got or OSError("no answer")
        return got

    def sleep(self, seconds):
        pass


AGENT = """name: {name}
image: logos-agent:test
policy: infra/agent-image/policy.yaml
timezone: UTC
model: {{provider: lmstudio, default: m, base_url: "http://192.0.2.50:1234/v1", gateway: true, context_length: 1000}}
session_reset: {{mode: daily, at_hour: 3}}
{extra}
"""


@pytest.fixture
def world(tmp_path, monkeypatch):
    """A repo with agents ``alex`` (and ``sam``), a HOME, and a context builder."""
    repo = tmp_path / "repo"
    (repo / "agents").mkdir(parents=True)
    (repo / "infra" / "agent-image").mkdir(parents=True)
    shutil.copy(REPO / "infra" / "agent-image" / "boundary.yaml", repo / "infra" / "agent-image" / "boundary.yaml")
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("LOGOS_HOME", str(home / ".logos"))
    env = {"HOME": str(home), "XDG_CONFIG_HOME": str(home / ".config"), "LOGOS_HOME": str(home / ".logos")}

    def agent(name, extra=""):
        (repo / "agents" / f"{name}.yaml").write_text(AGENT.format(name=name, extra=extra))

    def ctx(answer=None, http=None):
        rt = ar.AgentRuntime(repo, runner=FakeRunner(answer, http), env=env)
        return dc.Context(rt, env, now=NOW)

    agent("alex")
    return type("World", (), {"repo": repo, "home": home, "env": env, "agent": staticmethod(agent),
                              "ctx": staticmethod(ctx), "config": home / ".config" / "logos"})


def answers(phases="NAME PHASE\nalex 2026-11-30 Ready\n", volumes=("logos-home-alex",), prover="within_boundary",
            policy=None, providers="NAME TYPE\n", probe=None, containers=""):
    """A fake world: ``openshell sandbox list``, volumes, ``policy get``, the prover, the helper container."""
    def answer(argv):
        if argv[:3] == ["openshell", "sandbox", "list"]:
            return (0, phases, "") if phases is not None else (1, "", "gateway down")
        if argv[:3] == ["docker", "volume", "inspect"]:
            return (0, "[]", "") if argv[3] in volumes else (1, "", "no such volume")
        if argv[:3] == ["docker", "network", "inspect"]:
            return 0, "172.17.0.1\n", ""
        if argv[:2] == ["docker", "ps"]:
            return 0, containers, ""
        if argv[:3] == ["openshell", "policy", "get"]:
            return 0, json.dumps({"policy": policy or {"network_policies": {}}}), ""
        if argv[:3] == ["openshell", "provider", "list"]:
            return 0, providers, ""
        if argv[0] == "openshell-prover":
            return None if prover is None else (0, json.dumps({"result": prover, "reason": "too wide"}), "")
        if argv[:2] == ["docker", "run"]:
            return (0, json.dumps(probe), "") if probe is not None else (1, "", "no image")
        raise AssertionError(argv)
    return answer


def statuses(results):
    return [r[0] for r in (results if isinstance(results, list) else [results])]


# ── the read-only guard ───────────────────────────────────────────────────

@pytest.mark.parametrize("argv", [
    ["openshell", "sandbox", "list"],
    ["openshell", "policy", "get", "alex", "--base", "-o", "json"],
    ["openshell", "provider", "list"],
    ["docker", "ps", "-a"],
    ["docker", "run", "--rm", "--network", "none", "-v", "logos-home-a:/opt/data:ro", "img", "-c", "x"],
])
def test_read_only_allows(argv):
    assert dc.read_only(argv)


@pytest.mark.parametrize("argv", [
    ["openshell", "sandbox", "exec", "--name", "alex", "--", "sh"],
    ["openshell", "sandbox", "delete", "alex"],
    ["openshell", "provider", "update", "logos-alex-matrix"],
    ["openshell", "policy", "set", "alex"],
    ["docker", "rm", "-f", "logos-embed"],
    ["docker", "run", "--rm", "-v", "logos-home-a:/opt/data:ro", "img"],                       # has network
    ["docker", "run", "--rm", "--network", "none", "-v", "logos-home-a:/opt/data", "img"],     # writable
    ["docker", "run", "--rm", "--network", "none", "img"],                                    # no mount at all
    ["docker", "run", "--rm", "--network", "none", "--privileged", "-v", "v:/x:ro", "img"],
    ["docker", "volume", "create", "x"],
])
def test_read_only_refuses(argv):
    assert not dc.read_only(argv)


def test_runner_refuses_writes_and_posts():
    r = dc.ReadOnlyRunner(ar.Completed)
    with pytest.raises(dc.ReadOnlyError):
        r.run(["docker", "rm", "-f", "x"])
    with pytest.raises(dc.ReadOnlyError):
        r.http("http://127.0.0.1:1/", data=b"x")
    with pytest.raises(dc.ReadOnlyError):
        r.run_env(["openshell", "provider", "update"], {"K": "v"})


def test_runner_times_out(monkeypatch):
    def slow(*a, **k):
        raise subprocess.TimeoutExpired("x", 1)
    monkeypatch.setattr(dc.subprocess, "run", slow)
    p = dc.ReadOnlyRunner(ar.Completed, timeout=1).run(["docker", "ps"])
    assert p.returncode == 124 and "timed out" in p.stderr


def test_with_timeout_gives_up():
    assert dc.with_timeout(lambda: time.sleep(2) or 1, 0.05, "late") == "late"
    assert dc.with_timeout(lambda: 7, 1, "late") == 7


# ── 1. OpenShell ─────────────────────────────────────────────────────────

def test_sandbox_ready_and_proven(world):
    ctx = world.ctx(answers())
    (r,) = dc.check_sandboxes(ctx)
    assert r[0] == dc.OK and "proven within" in r[2]
    prover = [c for c in ctx.rt.runner.calls if c[0] == "openshell-prover"][0]
    assert not str(world.repo / ".rendered") in " ".join(prover)      # never writes into the repo
    assert not (world.repo / ".rendered").exists()


def test_sandbox_beyond_boundary_fails(world):
    (r,) = dc.check_sandboxes(world.ctx(answers(prover="exceeds_boundary")))
    assert r[0] == dc.FAIL and "exceeds_boundary" in r[2] and "boundary.yaml" in r[3]


def test_sandbox_unmodelled_rule_beyond_boundary_fails(world):
    policy = {"network_policies": {"sneaky": {"endpoints": [{"host": "203.0.113.7", "port": 9, "protocol": "mcp"}]}}}
    (r,) = dc.check_sandboxes(world.ctx(answers(policy=policy)))
    assert r[0] == dc.FAIL and "beyond_boundary" in r[2]


def test_sandbox_prover_missing_fails(world):
    (r,) = dc.check_sandboxes(world.ctx(answers(prover=None)))
    assert r[0] == dc.FAIL and "openshell-prover" in r[2]


def test_sandbox_missing_fails_with_fix(world):
    (r,) = dc.check_sandboxes(world.ctx(answers(phases="NAME PHASE\n")))
    assert r[0] == dc.FAIL and "Missing" in r[2] and "logos-agent up alex" in r[3]


def test_sandbox_absent_and_stopped_are_skipped(world):
    world.agent("sam")
    world.config.mkdir(parents=True, exist_ok=True)
    ar.set_stopped(world.env, "alex", True, by="test")
    results = dc.check_sandboxes(world.ctx(answers(volumes=("logos-home-alex",))))
    assert statuses(results) == [dc.SKIP, dc.SKIP]
    assert "stopped" in results[0][2] and "not set up" in results[1][2]


def test_test_agent_down_between_model_tests_is_skipped_not_failed(world):
    """13 Dec: the testing ground takes `bench` down after a test and keeps its home volume; the doctor said FAIL."""
    world.agent("bench", "role: test")
    ctx = world.ctx(answers(volumes=("logos-home-alex", "logos-home-bench"), probe=_probe()))
    results = dc.check_sandboxes(ctx)
    assert statuses(results) == [dc.OK, dc.SKIP]
    assert "up only during a model test" in results[1][2]
    assert [n for n, _ in ctx.running()] == ["alex"]          # its secrets and fresh start are not checked either


def test_test_agent_up_during_a_model_test_is_checked(world):
    world.agent("bench", "role: test")
    phases = "NAME PHASE\nalex 2026-11-30 Ready\nbench 2026-11-30 Provisioning\n"
    results = dc.check_sandboxes(world.ctx(answers(phases=phases, volumes=("logos-home-alex", "logos-home-bench"))))
    assert statuses(results) == [dc.OK, dc.FAIL] and "Provisioning" in results[1][2]


def test_agent_without_a_sandbox_is_skipped_everywhere(world):
    """`sandbox: false` (the evals' bench-peer): only a noticeboard token in a host volume, never a sandbox."""
    world.agent("peer", "role: test\nsandbox: false\nnoticeboard: true")
    ctx = world.ctx(answers(volumes=("logos-home-alex", "logos-home-peer"), probe=_probe()))
    results = dc.check_sandboxes(ctx)
    assert statuses(results) == [dc.OK, dc.SKIP] and "no sandbox by design" in results[1][2]
    assert [n for n, _ in ctx.running()] == ["alex"]


def test_openshell_down_fails(world):
    (r,) = dc.check_sandboxes(world.ctx(answers(phases=None)))
    assert r[0] == dc.FAIL and "gateway down" in r[2]


def test_prover_on_path(world, monkeypatch):
    monkeypatch.setattr(dc.shutil, "which", lambda n: None)
    assert dc.check_prover(world.ctx())[0] == dc.FAIL
    monkeypatch.setattr(dc.shutil, "which", lambda n: "/usr/bin/" + n)
    assert dc.check_prover(world.ctx())[0] == dc.OK


def test_network_approvals(world):
    ctx = world.ctx()
    assert dc.check_network_approvals(ctx)[0] == dc.OK               # none yet
    path = world.config / "network-approvals.json"
    path.parent.mkdir(parents=True)
    path.write_text("{not json")
    assert dc.check_network_approvals(ctx)[0] == dc.FAIL
    path.write_text(json.dumps({"agents": {"alex": {}}}))
    os.chmod(path, 0o644)
    assert dc.check_network_approvals(ctx)[0] == dc.WARN
    os.chmod(path, 0o600)
    r = dc.check_network_approvals(ctx)
    assert r[0] == dc.OK and "1 agent" in r[2]


# ── 2. Secrets ───────────────────────────────────────────────────────────

def _probe(**env):
    keys = {k: "none" for k in ("MATRIX_ACCESS_TOKEN", "LOGOS_MODEL_KEY", "LOGOS_HOUSE_TOKEN", "LOGOS_MAIL_TOKEN")}
    keys.update(env)
    return {"env": keys, "config": {"literal_bearer": 0, "reset_plugin": True, "reset_mode": "daily", "reset_hour": 3},
            "jobs": {"consolidate": {}}, "runs": {"consolidate": {"status": "completed", "at": "2026-11-30T02:31:00"}},
            "sessions": {"messages_since": 0, "in_old_session": 0, "last_started": NOW - 3600}}


def _host_store(world, **values):
    from gateway import agent_secrets
    agent_secrets.save(world.env, "alex", values)


PROVIDERS = "NAME TYPE\nlogos-alex-matrix generic\nlogos-alex-model generic\n"


def _all_text(results):
    return json.dumps(results)


def test_secrets_all_placeholders_pass(world):
    _host_store(world, MATRIX_ACCESS_TOKEN=SECRET, LOGOS_MODEL_KEY=SECRET)
    probe = _probe(MATRIX_ACCESS_TOKEN="placeholder", LOGOS_MODEL_KEY="placeholder")
    results = dc.check_agent_secrets(world.ctx(answers(probe=probe, providers=PROVIDERS)))
    assert statuses(results) == [dc.OK] and "2 placeholder(s): matrix, model" in results[0][2]
    assert SECRET not in _all_text(results)


def test_secrets_switched_on_but_real_fails(world):
    _host_store(world, MATRIX_ACCESS_TOKEN=SECRET)
    probe = _probe(MATRIX_ACCESS_TOKEN="placeholder", LOGOS_MODEL_KEY="real")
    results = dc.check_agent_secrets(world.ctx(answers(probe=probe, providers=PROVIDERS)))
    assert dc.FAIL in statuses(results)
    fail = [r for r in results if r[0] == dc.FAIL][0]
    assert "model" in fail[2] and "logos-agent up alex" in fail[3]
    assert SECRET not in _all_text(results)


def test_secrets_switched_off_real_is_a_note_not_a_warning(world):
    """13 Dec, fresh install: the secrets whose placeholders are off by default were a WARN telling a stranger to set
    credential_placeholders. Off is what the agent was built with: OK, with a note."""
    _host_store(world, MATRIX_ACCESS_TOKEN=SECRET, LOGOS_MODEL_KEY=SECRET)
    probe = _probe(MATRIX_ACCESS_TOKEN="placeholder", LOGOS_MODEL_KEY="placeholder",
                   LOGOS_HOUSE_TOKEN="real", LOGOS_MAIL_TOKEN="real")
    probe["config"]["literal_bearer"] = 2
    (r,) = dc.check_agent_secrets(world.ctx(answers(probe=probe, providers=PROVIDERS)))
    assert r[0] == dc.OK and "house, mail" in r[2] and "2 token(s) in config.yaml" in r[2] and r[3] == ""
    assert SECRET not in _all_text([r])


def test_secrets_switched_on_in_local_yaml(world):
    (world.repo / "agents" / "alex.local.yaml").write_text("credential_placeholders: {house: true}\n")
    probe = _probe(LOGOS_HOUSE_TOKEN="real")
    results = dc.check_agent_secrets(world.ctx(answers(probe=probe)))
    assert statuses(results) == [dc.FAIL] and "house" in results[0][2]


def test_secrets_placeholder_without_provider_or_host_value_fails(world):
    probe = _probe(MATRIX_ACCESS_TOKEN="placeholder")
    (r,) = dc.check_agent_secrets(world.ctx(answers(probe=probe, providers="NAME TYPE\n")))
    assert r[0] == dc.FAIL and "matrix" in r[2]


def test_secrets_unreadable_home_warns(world):
    (r,) = dc.check_agent_secrets(world.ctx(answers(probe=None)))
    assert r[0] == dc.WARN


def test_secret_files_modes(world):
    ctx = world.ctx()
    assert dc.check_secret_files(ctx)[0] == dc.SKIP
    store = world.config / "agent-secrets"
    store.mkdir(parents=True)
    os.chmod(store, 0o700)
    (store / "alex.env").write_text("X=1\n")
    os.chmod(store / "alex.env", 0o600)
    (world.config / "alert-text.key").write_text("k")
    os.chmod(world.config / "alert-text.key", 0o600)
    r = dc.check_secret_files(ctx)
    assert r[0] == dc.OK and "2 file(s)" in r[2]
    os.chmod(world.config / "alert-text.key", 0o644)
    r = dc.check_secret_files(ctx)
    assert r[0] == dc.FAIL and "alert-text.key is 0644" in r[2] and "chmod 600" in r[3]
    os.chmod(world.config / "alert-text.key", 0o600)
    os.chmod(store, 0o755)
    assert dc.check_secret_files(ctx)[0] == dc.FAIL


# ── 3. The daily fresh start ─────────────────────────────────────────────

def test_boundary_epoch_is_last_three_oclock(world):
    ctx = world.ctx()
    ctx.now = 1_764_475_200.0 + 3600 * 10      # some afternoon (UTC)
    b = ctx.boundary_epoch({"timezone": "UTC", "session_reset": {"at_hour": 3}})
    assert time.strftime("%H:%M", time.gmtime(b)) == "03:00" and 0 <= ctx.now - b < 86400
    ctx.now = b - 60                           # 02:59: yesterday's
    assert ctx.boundary_epoch({"timezone": "UTC", "session_reset": {"at_hour": 3}}) == b - 86400


def test_fresh_start_ok(world):
    probe = _probe()
    probe["sessions"] = {"messages_since": 4, "in_old_session": 0, "last_started": NOW - 600}
    (r,) = dc.check_fresh_start(world.ctx(answers(probe=probe)))
    assert r[0] == dc.OK and "new conversation since 03:00" in r[2] and "brain tidy ok" in r[2]


def test_fresh_start_quiet_morning_is_ok(world):
    (r,) = dc.check_fresh_start(world.ctx(answers(probe=_probe())))
    assert r[0] == dc.OK and "no chat message since 03:00" in r[2]


def test_fresh_start_not_configured_fails(world):
    probe = _probe()
    probe["config"]["reset_plugin"] = False
    (r,) = dc.check_fresh_start(world.ctx(answers(probe=probe)))
    assert r[0] == dc.FAIL and "logos-agent up alex" in r[3]


def test_fresh_start_old_session_warns(world):
    probe = _probe()
    probe["sessions"] = {"messages_since": 3, "in_old_session": 3, "last_started": NOW - 90000}
    (r,) = dc.check_fresh_start(world.ctx(answers(probe=probe)))
    assert r[0] == dc.WARN and "started before it" in r[2]


def test_fresh_start_failed_tidy_warns(world):
    probe = _probe()
    probe["runs"]["consolidate"] = {"status": "failed", "at": "2026-11-30T02:30:05"}
    (r,) = dc.check_fresh_start(world.ctx(answers(probe=probe)))
    assert r[0] == dc.WARN and "brain tidy failed" in r[2]
    probe["jobs"] = {}
    (r,) = dc.check_fresh_start(world.ctx(answers(probe=probe)))
    assert r[0] == dc.WARN and "missing" in r[2]


def test_tidy_job_made_again_since_its_last_due_time_is_not_never_run(world):
    """Each `up` makes the jobs again (new ids, no last run): until the tidy is next due that is not "never run"."""
    probe = _probe()
    probe["runs"] = {}
    made, due = NOW - 3600, NOW + 7200
    iso = lambda t: datetime.fromtimestamp(t, timezone.utc).isoformat()
    probe["jobs"] = {"consolidate": {"created": iso(made), "next_run": iso(due), "last_run": "", "last_status": ""}}
    ctx = world.ctx(answers(probe=probe))
    ctx.now = NOW
    (r,) = dc.check_fresh_start(ctx)
    assert r[0] == dc.OK and "not due since the agent was last set up" in r[2] and "not run yet" not in r[2]
    # made more than a day ago and still no run: that is a tidy that never ran
    probe["jobs"]["consolidate"]["created"] = iso(NOW - 3 * 86400)
    ctx = world.ctx(answers(probe=probe))
    ctx.now = NOW
    (r,) = dc.check_fresh_start(ctx)
    assert "brain tidy not run yet" in r[2]


def test_tidy_outcome_from_the_jobs_own_record_when_the_executions_are_gone(world):
    """hermes keeps only its newest executions; the job's own last run says how the night went."""
    probe = _probe()
    probe["runs"] = {}
    probe["jobs"] = {"consolidate": {"last_run": "2026-11-30T02:31:00+00:00", "last_status": "ok"}}
    (r,) = dc.check_fresh_start(world.ctx(answers(probe=probe)))
    assert r[0] == dc.OK and "brain tidy ok 2026-11-30 02:31" in r[2]
    probe["jobs"]["consolidate"]["last_status"] = "error"
    (r,) = dc.check_fresh_start(world.ctx(answers(probe=probe)))
    assert r[0] == dc.WARN and "brain tidy failed (error)" in r[2]


def test_fresh_start_skipped_without_reset(world):
    (world.repo / "agents" / "alex.local.yaml").write_text("session_reset: {mode: none}\n")
    (r,) = dc.check_fresh_start(world.ctx(answers(probe=_probe())))
    assert r[0] == dc.SKIP


# ── the helper's script, run for real on a fake home ─────────────────────

def test_probe_script_reports_kinds_never_values(tmp_path):
    h = tmp_path / "data"
    (h / "cron").mkdir(parents=True)
    (h / ".env").write_text(f"MATRIX_ACCESS_TOKEN=openshell:resolve:env:sabc_MATRIX_ACCESS_TOKEN\n"
                            f"LOGOS_HOUSE_TOKEN={SECRET}\nAPI_SERVER_KEY={SECRET}\n")
    (h / "config.yaml").write_text("plugins:\n  enabled: [hermes-session-reset-policy]\nsession_reset:\n"
                                   "  mode: daily\n  at_hour: 3\nmcp_servers:\n  house:\n    headers:\n"
                                   f"      Authorization: Bearer {SECRET}\n  calendar:\n    headers:\n"
                                   "      Authorization: Bearer ${LOGOS_CALENDAR_TOKEN}\n")
    (h / "cron" / "jobs.json").write_text(json.dumps({"jobs": [{"id": "j1", "name": "consolidate"}]}))
    e = sqlite3.connect(h / "cron" / "executions.db")
    e.execute("create table executions (job_id, status, claimed_at, started_at, finished_at, error)")
    e.execute("insert into executions values ('j1', 'completed', '2026-11-30T02:30:00', '', '2026-11-30T02:31:00', '')")
    e.commit()
    e.close()
    boundary = 1000.0
    s = sqlite3.connect(h / "state.db")
    s.execute("create table sessions (id, source, user_id, started_at, ended_at)")
    s.execute("create table messages (id, session_id, role, timestamp, content)")
    s.executemany("insert into sessions values (?, ?, '', ?, null)", [("old", "matrix", 500.0), ("new", "matrix", 1100.0),
                                                                      ("cron_x", "cron", 1200.0)])
    s.executemany("insert into messages values (?, ?, ?, ?, '')", [(1, "old", "user", 600.0), (2, "new", "user", 1100.0),
                                                                    (3, "old", "user", 1150.0), (4, "cron_x", "user", 1200.0)])
    s.commit()
    s.close()
    keys = ["MATRIX_ACCESS_TOKEN", "LOGOS_HOUSE_TOKEN", "LOGOS_MAIL_TOKEN"]
    p = subprocess.run([sys.executable, "-c", dc.PROBE, json.dumps(keys), str(boundary)], capture_output=True,
                       text=True, env={**os.environ, "LOGOS_DOCTOR_HOME": str(h)}, timeout=30)
    assert p.returncode == 0, p.stderr
    assert SECRET not in p.stdout + p.stderr
    out = json.loads(p.stdout)
    assert out["env"] == {"MATRIX_ACCESS_TOKEN": "placeholder", "LOGOS_HOUSE_TOKEN": "real", "LOGOS_MAIL_TOKEN": "none"}
    assert out["config"] == {"literal_bearer": 1, "reset_plugin": True, "reset_mode": "daily", "reset_hour": 3}
    assert out["runs"]["consolidate"]["status"] == "completed"
    assert out["sessions"] == {"messages_since": 2, "in_old_session": 1, "last_started": 1100.0}
    assert out["jobs"]["consolidate"] == {"schedule": "", "last_status": "", "last_run": "", "created": "", "next_run": ""}


def test_probe_counts_only_messages_a_person_sent(tmp_path):
    """hermes writes "user" rows nobody sent into a room's conversation (a scheduled message's delivery, a speaker
    exchange); they never pass the reset plugin, so they sit in the old conversation by design and are not counted."""
    h = tmp_path / "data"
    h.mkdir()
    s = sqlite3.connect(h / "state.db")
    s.execute("create table sessions (id, source, user_id, started_at, ended_at)")
    s.execute("create table messages (id, session_id, role, timestamp, content, platform_message_id)")
    s.executemany("insert into sessions values (?, 'matrix', '', ?, null)", [("old", 500.0), ("new", 1100.0)])
    s.executemany("insert into messages values (?, ?, 'user', ?, '', ?)",
                  [(1, "old", 1150.0, None), (2, "old", 1160.0, None),          # mirrored into the room's old conversation
                   (3, "new", 1100.0, "$event1"), (4, "new", 1200.0, "$event2")])
    s.commit()
    s.close()
    p = subprocess.run([sys.executable, "-c", dc.PROBE, "[]", "1000.0"], capture_output=True, text=True,
                       env={**os.environ, "LOGOS_DOCTOR_HOME": str(h)}, timeout=30)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout)["sessions"] == {"messages_since": 2, "in_old_session": 0, "last_started": 1100.0}


def _run_probe_on(tmp_path, rows):
    """The probe over a made-up state.db: sessions 'old' (before the 1000.0 boundary) and 'new' (after); *rows* are
    (id, session, role, timestamp, platform id, display_kind, has tool calls). Content is always empty."""
    h = tmp_path / "data"
    h.mkdir()
    s = sqlite3.connect(h / "state.db")
    s.execute("create table sessions (id, source, user_id, started_at, ended_at)")
    s.execute("create table messages (id integer primary key, session_id, role, timestamp, content, tool_calls, "
              "platform_message_id, display_kind)")
    s.executemany("insert into sessions values (?, 'matrix', '', ?, null)", [("old", 500.0), ("new", 1100.0)])
    s.executemany("insert into messages values (?, ?, ?, ?, '', ?, ?, ?)",
                  [(i, sid, role, ts, "[]" if calls else None, pid, kind) for i, sid, role, ts, pid, kind, calls in rows])
    s.commit()
    s.close()
    p = subprocess.run([sys.executable, "-c", dc.PROBE, "[]", "1000.0"], capture_output=True, text=True,
                       env={**os.environ, "LOGOS_DOCTOR_HOME": str(h)}, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout)["sessions"]


def test_probe_counts_a_message_without_an_id_that_the_agent_answered(tmp_path):
    """A person's message the platform gave no id still counts: the agent answered it (its row comes next)."""
    rows = [(1, "old", "user", 600.0, "$e0", None, False), (2, "old", "assistant", 601.0, None, None, False),
            (3, "old", "user", 1150.0, None, None, False),                   # a person's, no id, went to the old one
            (4, "old", "assistant", 1151.0, None, None, True), (5, "old", "tool", 1152.0, None, None, False),
            (6, "old", "assistant", 1153.0, None, None, False),
            (7, "new", "user", 1200.0, None, None, False), (8, "new", "assistant", 1201.0, None, None, False)]
    assert _run_probe_on(tmp_path, rows) == {"messages_since": 2, "in_old_session": 1, "last_started": 1100.0}


def test_probe_still_leaves_out_mirrors_and_notices_without_an_id(tmp_path):
    """No false alarms: mirrors at a turn boundary, mirrors landing inside a running turn, and hermes's own typed
    notices are not a person's message, even when an agent row follows them."""
    rows = [(1, "old", "user", 600.0, "$e0", None, False), (2, "old", "assistant", 601.0, None, None, False),
            (3, "old", "user", 1150.0, None, None, False),                   # scheduled message's mirror, unanswered
            (4, "old", "user", 1160.0, None, None, False),                   # speaker exchange's mirror, unanswered
            (5, "new", "user", 1200.0, "$e1", None, False),                  # a person's turn ...
            (6, "new", "user", 1201.0, None, None, False),                   # ... a mirror lands before the reply
            (7, "new", "assistant", 1202.0, None, None, True), (8, "new", "tool", 1203.0, None, None, False),
            (9, "new", "user", 1204.0, None, None, False),                   # ... or between tool rows
            (10, "new", "assistant", 1205.0, None, None, True),
            (11, "new", "user", 1206.0, None, None, False),                  # ... or after a tool call
            (12, "new", "assistant", 1207.0, None, None, False),
            (13, "new", "user", 1300.0, None, "internal_notification", False),  # hermes's own notice turn
            (14, "new", "assistant", 1301.0, None, None, False)]
    assert _run_probe_on(tmp_path, rows) == {"messages_since": 1, "in_old_session": 0, "last_started": 1100.0}

def test_probe_runs_in_a_no_network_read_only_helper(world):
    ctx = world.ctx(answers(probe=_probe()))
    ctx.probe("alex", ctx.rt.load("alex"))
    (call,) = [c for c in ctx.rt.runner.calls if c[:2] == ["docker", "run"]]
    assert call[:5] == ["docker", "run", "--rm", "--network", "none"]
    assert "logos-home-alex:/opt/data:ro" in call and "logos-agent:test" in call


# ── 4. Services, deploy, disk, backup ────────────────────────────────────

GUARD = "http://172.17.0.1:8094/guard/health"


def test_model_guard(world):
    assert dc.check_model_guard(world.ctx(answers()))[0] == dc.SKIP
    up = answers(containers="logos-model-guard\n")
    assert dc.check_model_guard(world.ctx(up))[0] == dc.FAIL
    off = {GUARD: json.dumps({"ok": True, "model_server_off": True, "off_since": NOW - 60}).encode()}
    r = dc.check_model_guard(world.ctx(up, off))
    assert r[0] == dc.WARN and "model server is off" in r[2]
    ok = {GUARD: json.dumps({"ok": True, "model_server_off": False, "queue": {"waiting": [1, 2]}}).encode()}
    r = dc.check_model_guard(world.ctx(up, ok))
    assert r[0] == dc.OK and "2 waiting" in r[2]
    # as the guard really answers: a count, with the line beside it
    real = {GUARD: json.dumps({"ok": True, "model_server_off": False, "queue": {"running": 1, "waiting": 2, "line": [{}, {}]}}).encode()}
    r = dc.check_model_guard(world.ctx(up, real))
    assert r[0] == dc.OK and "2 waiting" in r[2]


def test_web_search_says_how_the_last_searches_went(world):
    url = "http://172.17.0.1:8096/health"
    assert dc.check_web_search(world.ctx(answers()))[0] == dc.SKIP
    up = answers(containers="logos-reader\n")
    assert dc.check_web_search(world.ctx(up))[0] == dc.FAIL

    def got(search):
        return dc.check_web_search(world.ctx(up, {url: json.dumps({"status": "ok", "search": search}).encode()}))
    assert got({"searches": 0})[0] == dc.OK
    r = got({"searches": 9, "ok": 9, "last": "ok", "run": 0, "not_answering": ["google"], "at": NOW})
    assert r[0] == dc.OK and "9 of 9" in r[2] and "google" in r[2]
    r = got({"searches": 9, "ok": 2, "unrelated": 7, "last": "unrelated", "run": 3, "not_answering": [], "at": NOW})
    assert r[0] == dc.FAIL and "last 3 searches" in r[2] and "nothing about the search" in r[2]      # three in a row: not working
    r = got({"searches": 9, "ok": 2, "unrelated": 7, "last": "unrelated", "run": 2, "not_answering": [], "at": NOW})
    assert r[0] == dc.WARN and "last 2 searches" in r[2]
    r = got({"searches": 9, "ok": 8, "unrelated": 1, "last": "unrelated", "run": 1, "not_answering": [], "at": NOW})
    assert r[0] == dc.OK                                   # one alone can be a corrected spelling
    r = got({"searches": 1, "ok": 0, "silent": 1, "last": "silent", "run": 1, "not_answering": ["brave"], "at": NOW})
    assert r[0] == dc.WARN and "last search found nothing" in r[2] and "brave" in r[2]


def test_embedder(world):
    assert dc.check_embedder(world.ctx(answers()))[0] == dc.SKIP
    up = answers(containers="logos-embed\n")
    assert dc.check_embedder(world.ctx(up))[0] == dc.FAIL
    assert dc.check_embedder(world.ctx(up, {"http://172.17.0.1:8108/health": b"{}"}))[0] == dc.OK


def test_calendar_origin_key_and_household_people(world):
    import hashlib
    ch = world.ctx(answers()).sibling("calendar_host")
    assert dc.check_calendar_origin(world.ctx(answers()))[0][0] == dc.SKIP
    up = answers(containers="logos-calendar-service\n")
    assert dc.check_calendar_origin(world.ctx(up))[0][0] == dc.FAIL                               # does not answer
    url = f"http://172.17.0.1:{ch.SERVICE_PORT}/health"
    key = ch.CalendarHost(world.ctx(up).rt).origin_key()
    fp = hashlib.sha256(bytes.fromhex(key)).hexdigest()[:8]
    ok = json.dumps({"status": "ok", "origin_key": fp, "household_people": {"household": 2}}).encode()
    assert statuses(dc.check_calendar_origin(world.ctx(up, {url: ok}))) == [dc.OK, dc.OK]
    stale = json.dumps({"status": "ok", "origin_key": "00000000", "household_people": {"household": 2}}).encode()
    got = dc.check_calendar_origin(world.ctx(up, {url: stale}))
    assert statuses(got) == [dc.FAIL, dc.OK] and "busy times only" in got[0][2]
    none = json.dumps({"status": "ok", "origin_key": fp, "household_people": {"household": 0}}).encode()
    assert statuses(dc.check_calendar_origin(world.ctx(up, {url: none}))) == [dc.OK, dc.WARN]
    nohouse = json.dumps({"status": "ok", "origin_key": fp, "household_people": {}}).encode()
    assert statuses(dc.check_calendar_origin(world.ctx(up, {url: nohouse}))) == [dc.SKIP]


def test_voice_off_is_skipped(world):
    results = dc.check_voice(world.ctx(answers()))
    assert statuses(results) == [dc.SKIP] * 3
    assert all("house speaker" in r[2] for r in results)        # not "voice is off" (12 Dec): voice notes are logos-voice


def test_voice_notes(world):
    """12 Dec: the doctor said "voice is off on this machine" while logos-voice ran the voice notes."""
    assert dc.check_voice_notes(world.ctx(answers()))[0] == dc.SKIP
    up = answers(containers="logos-voice\n")
    assert dc.check_voice_notes(world.ctx(up))[0] == dc.FAIL
    r = dc.check_voice_notes(world.ctx(up, {"http://172.17.0.1:8093/health": b"{}"}))
    assert r[0] == dc.OK and r[1] == "Voice notes (logos-voice)"


def test_voice_on(world):
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(4)
    port = srv.getsockname()[1]
    try:
        world.config.mkdir(parents=True)
        (world.config / "speaker").write_text(f"TTS_BIND=127.0.0.1\nTTS_PORT={port}\nWAKE_PORT={port + 1 if port < 65535 else 1}\n")
        results = dc.check_voice(world.ctx(answers(containers="logos-tts\nlogos-wake\n")))
    finally:
        srv.close()
    tts, stt, wake = results
    assert tts[0] == dc.OK and stt[0] == dc.SKIP and wake[0] == dc.FAIL


def test_deploy_status(world):
    ctx = world.ctx()
    r = dc.check_deploy(ctx)
    assert r[0] == dc.OK and "none yet" in r[2]          # a new install has nothing to deploy yet (12 Dec)
    status = world.home / ".logos" / "deploy-status.json"
    status.parent.mkdir(parents=True, exist_ok=True)
    for state, want in (("done", dc.OK), ("problems", dc.WARN), ("running", dc.WARN), ("failed", dc.FAIL)):
        status.write_text(json.dumps({"state": state, "finished": "2026-11-30T10:00:00Z", "after": "0078fac1234",
                                      "error": "boom"}))
        r = dc.check_deploy(ctx)
        assert r[0] == want, state
    assert "boom" in r[2] and "deploy-output.txt" in r[3]


def test_disk(world, monkeypatch):
    from collections import namedtuple
    U = namedtuple("U", "total used free")
    monkeypatch.setattr(dc.shutil, "disk_usage", lambda p: U(100 * 1024 ** 3, 50 * 1024 ** 3, 50 * 1024 ** 3))
    assert set(statuses(dc.check_disk(world.ctx()))) == {dc.OK}
    # It says which share it is: "(76%)" alone read as used (clean install, 12 Dec).
    assert dc.check_disk(world.ctx())[0][2] == "50.0 GB free of 100 GB (50% free)"
    monkeypatch.setattr(dc.shutil, "disk_usage", lambda p: U(100 * 1024 ** 3, 90 * 1024 ** 3, 10 * 1024 ** 3))
    assert dc.WARN in statuses(dc.check_disk(world.ctx()))
    monkeypatch.setattr(dc.shutil, "disk_usage", lambda p: U(100 * 1024 ** 3, 99 * 1024 ** 3, 1 * 1024 ** 3))
    assert dc.FAIL in statuses(dc.check_disk(world.ctx()))


def test_backup_export(world, monkeypatch):
    from gateway import backups
    monkeypatch.setattr(backups, "where", lambda folder, data=None: backups.NETWORK)
    ctx = world.ctx()
    r = dc.check_backup(ctx)
    assert r[0] == dc.WARN and "never succeeded" in r[2]
    share = world.home / "share"
    share.mkdir()
    (world.home / ".logos").mkdir(exist_ok=True)
    (world.home / ".logos" / ".env").write_text(f"OTHER=1\nLOGOS_BACKUP_DIR={share}\n")
    prom = share / "logos_backup_export.prom"
    for hours, want in ((3, dc.OK), (30, dc.WARN), (80, dc.FAIL)):
        prom.write_text("# HELP x\nlogos_backup_export_last_success_timestamp_seconds "
                        f"{int(NOW - hours * 3600)}\nlogos_backup_export_bytes 10\n")
        r = dc.check_backup(ctx)
        assert r[0] == want and f"{hours} h ago" in r[2]
    # Fine, but on the same disk as Logos: a WARN that says so and how (13 Dec); late or failing still say that first.
    seen = []
    monkeypatch.setattr(backups, "where", lambda folder, data=None: seen.append((folder, data)) or backups.SAME_DISK)
    prom.write_text(f"logos_backup_export_last_success_timestamp_seconds {int(NOW - 3 * 3600)}\n")
    r = dc.check_backup(ctx)
    assert r[0] == dc.WARN and "same disk as Logos" in r[2] and "LOGOS_BACKUP_DIR" in r[3]
    assert seen == [(share, world.home / ".logos")]
    prom.write_text(f"logos_backup_export_last_success_timestamp_seconds {int(NOW - 80 * 3600)}\n")
    assert dc.check_backup(ctx)[0] == dc.FAIL
    monkeypatch.setattr(backups, "where", lambda folder, data=None: backups.OTHER_DISK)
    prom.write_text(f"logos_backup_export_last_success_timestamp_seconds {int(NOW - 3 * 3600)}\n")
    assert dc.check_backup(ctx)[0] == dc.OK


# ── running them all ──────────────────────────────────────────────────────

def test_run_all_turns_a_broken_check_into_a_fail(world, monkeypatch):
    def boom(ctx):
        raise RuntimeError("kaput")
    monkeypatch.setattr(dc, "SECTIONS", [("X", boom), ("X", lambda ctx: (dc.OK, "fine", "", ""))])
    results = dc.run_all(world.ctx())
    assert [r[1][0] for r in results] == [dc.FAIL, dc.OK] and "kaput" in results[0][1][2]


def test_run_all_on_a_fake_machine_stays_read_only(world, monkeypatch):
    """Every check against one fake machine: no crash, every command read-only (the runner asserts)."""
    monkeypatch.setattr(dc.shutil, "which", lambda n: "/usr/bin/" + n)
    _host_store(world, MATRIX_ACCESS_TOKEN=SECRET)
    probe = _probe(MATRIX_ACCESS_TOKEN="placeholder")
    ctx = world.ctx(answers(probe=probe, providers="NAME TYPE\nlogos-alex-matrix generic\n"))
    results = dc.run_all(ctx)
    assert results and all(r[1][0] in (dc.OK, dc.WARN, dc.FAIL, dc.SKIP) for r in results)
    assert not any("check broke" in r[1][2] for r in results), results
    assert SECRET not in json.dumps(results)


def test_doctor_json_and_exit_code(monkeypatch, capsys):
    monkeypatch.setattr(doctor, "CHECKS", [lambda: (doctor.OK, "A", "fine")])

    class Args:
        json = True
        host_only = False
    monkeypatch.setattr(dc, "make_context", lambda: None)
    monkeypatch.setattr(dc, "run_all", lambda ctx: [("Secrets (S7.3)", (dc.WARN, "Secrets alex", "house real", "switch it"))])
    assert doctor.run_doctor(Args()) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] and out["warned"] == 1
    assert out["checks"][1] == {"section": "Secrets (S7.3)", "status": "WARN", "label": "Secrets alex",
                                "detail": "house real", "fix": "switch it"}
    monkeypatch.setattr(dc, "run_all", lambda ctx: [("Services", (dc.FAIL, "Embedder", "down", "docker logs"))])
    assert doctor.run_doctor(Args()) == 1
    Args.json = False
    assert doctor.run_doctor(Args()) == 1
    text = capsys.readouterr().out
    assert "FAIL  Embedder: down" in text and "fix: docker logs" in text


def test_fix_text_points_at_where_the_agent_is_defined(world):
    # A person's agent added from People lives outside the repo (clean install, 12 Dec: the fix named agents/<name>.local.yaml).
    private = world.home / ".logos" / "people" / "agents"
    private.mkdir(parents=True)
    (private / "sam.yaml").write_text("name: sam\n")
    ctx = world.ctx()
    assert dc._settings_file(ctx, "alex") == "agents/alex.local.yaml"
    assert dc._settings_file(ctx, "sam") == "~/.logos/people/agents/sam.yaml"
