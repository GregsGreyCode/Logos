"""Unit tests for gateway/agent_runtime.py and OpenShellBackend (S2.6).

Everything external goes through ``FakeRunner``: no test here runs the real
``docker`` or ``openshell`` binaries or makes an HTTP call.
"""

from __future__ import annotations

import importlib.util
import json
import re
import time

import yaml
import subprocess
from importlib.machinery import SourceFileLoader
from pathlib import Path

import pytest

from gateway import agent_runtime as art
from gateway import sandbox_backend as sb
from gateway.agent_runtime import AgentRuntime, AgentRuntimeError, Completed
from gateway.sandbox_backend import NullBackend, OpenShellBackend, SandboxBackend

REPO = Path(__file__).resolve().parents[2]

# `openshell sandbox list` as the CLI prints it on a terminal: bold header,
# coloured phase in the last column.
LISTING = (
    "\x1b[1mNAME\x1b[0m    \x1b[1mNAMESPACE\x1b[0m  \x1b[1mCREATED\x1b[0m              \x1b[1mPHASE\x1b[0m\n"
    "gary    openshell  2026-11-15 09:12:44  \x1b[32mReady\x1b[0m\n"
    "bench   openshell  2026-11-15 21:03:10  \x1b[33mProvisioning\x1b[0m\n"
    "bela    openshell  2026-11-14 18:40:02  \x1b[2mStopped\x1b[0m\n"
    "broken  openshell  2026-11-13 07:00:00  \x1b[31mError\x1b[0m\n"
    "stray   openshell  2026-11-12 07:00:00  \x1b[32mReady\x1b[0m\n"
)

CRON_LIST = (
    "Scheduled jobs:\n"
    "  0123456789ab [active]\n"
    "    Name:      brain-commit\n"
    "  ba9876543210 [active]\n"
    "    Name:      consolidate\n"
)


class FakeRunner:
    """Records every call; answers from in-memory state."""

    def __init__(self, listing: str = "", volumes=(), files=None):
        self.listing = listing
        self.volumes = set(volumes)
        self.files = dict(files or {})       # (volume, rel) -> content
        self.calls: list[list[str]] = []
        self.inputs: list = []
        self.http_calls: list[tuple] = []
        self.http_response = b'{"data": []}'
        self.slept = 0.0
        self.after_create = "Ready"
        self.after_start = "Ready"            # F12: the phase `openshell sandbox start` leaves
        self.prover_result = "within_boundary"
        self.proved: list[list[str]] = []
        self.fail: dict[tuple, Completed] = {}
        self.providers: dict[str, str] = {}   # E7: provider name -> profile id
        self.profiles: set[str] = set()
        self.env_calls: list[tuple] = []       # (argv, env) of run_env

    # -- Runner protocol --
    def run(self, argv, *, input=None, text=True):
        argv = list(argv)
        self.calls.append(argv)
        self.inputs.append(input)
        for prefix, result in self.fail.items():
            if tuple(argv[:len(prefix)]) == prefix:
                return result
        empty = "" if text else b""
        if argv[0] == "tar":
            return Completed(0, b"TARBYTES", b"")
        if argv[:3] == ["docker", "volume", "inspect"]:
            exists = argv[3] in self.volumes or any(k[0] == argv[3] for k in self.files)
            return Completed(0 if exists else 1, "", "")
        if argv[:3] == ["docker", "volume", "create"]:
            self.volumes.add(argv[-1])
            return Completed(0, "", "")
        if argv[:2] == ["docker", "run"]:
            if "cat" in argv and argv[-1].startswith("/v/"):      # get()
                vol = argv[argv.index("-v") + 1].split(":")[0]
                key = (vol, argv[-1][3:])
                return Completed(0, self.files[key], "") if key in self.files else Completed(1, "", "no such file")
            return Completed(0, empty, empty)
        if argv[:3] == ["openshell", "sandbox", "list"]:
            return Completed(0, self.listing, "")
        if argv[:3] == ["openshell", "sandbox", "delete"]:
            self.listing = "".join(l for l in self.listing.splitlines(True) if l.split()[0] != argv[3])
            return Completed(0, "", "")
        if argv[:3] in (["openshell", "sandbox", "stop"], ["openshell", "sandbox", "start"]):   # F12
            to = "Stopped" if argv[2] == "stop" else self.after_start
            self.listing = "".join(f"{l.split()[0]}  openshell  now  {to}\n" if l.split() and l.split()[0] == argv[3] else l
                                   for l in self.listing.splitlines(True))
            return Completed(0, "", "")
        if argv[:3] == ["openshell", "sandbox", "create"]:
            name = argv[argv.index("--name") + 1]
            self.listing += f"{name}  openshell  now  \x1b[32m{self.after_create}\x1b[0m\n"
            return Completed(0, "", "")
        if argv[:3] == ["openshell", "sandbox", "exec"]:
            script = argv[-1]
            if "/health" in script:
                return Completed(0, "200", "")
            if "cron list" in script:
                return Completed(0, CRON_LIST, "")
            return Completed(0, "", "")
        if argv[:3] == ["docker", "network", "inspect"]:
            return Completed(0, "172.17.0.1\n", "")
        # F47 phase 2: the embedder container, started on the `up` of every agent with a vault
        if argv[:2] == ["docker", "ps"] and "name=^logos-embed$" in argv:
            return Completed(0, "", "")
        if argv[:3] == ["docker", "image", "inspect"] and argv[3] == "logos-embed:1":
            return Completed(0, "[]", "")
        if argv[:3] == ["docker", "rm", "-f"] and argv[3] == "logos-embed":
            return Completed(0, "", "")
        if argv[0] == "openshell-prover":      # F13: tests/unit/test_boundary.py runs the real one
            self.proved.append(argv)
            return Completed(0, json.dumps({"result": self.prover_result}), "")
        if argv[:3] == ["openshell", "provider", "list"]:
            rows = "".join(f"{n}  {t}  1  0\n" for n, t in self.providers.items())
            return Completed(0, "NAME  TYPE  CREDENTIAL_KEYS  CONFIG_KEYS\n" + rows, "")
        if argv[:3] == ["openshell", "provider", "delete"]:
            self.providers.pop(argv[3], None)
            return Completed(0, "", "")
        if argv[:3] == ["openshell", "profile", "export"]:
            return Completed(0, f"id: {argv[3]}\nresource_version: 3\n", "") if argv[3] in self.profiles \
                else Completed(1, "", "provider profile not found")
        if argv[:3] == ["openshell", "profile", "import"]:
            self.profiles.add(yaml.safe_load(Path(argv[-1]).read_text())["id"])
            return Completed(0, "Imported 1 provider profile.", "")
        if argv[:3] == ["openshell", "profile", "update"]:
            return Completed(0, "", "")
        if argv[:3] == ["openshell", "profile", "delete"]:
            self.profiles.discard(argv[3])
            return Completed(0, "", "")
        raise AssertionError(f"unexpected command: {argv}")

    def run_env(self, argv, env):
        argv = list(argv)
        self.calls.append(argv)
        self.inputs.append(None)
        self.env_calls.append((argv, dict(env)))
        if argv[:3] == ["openshell", "provider", "create"]:
            self.providers[argv[argv.index("--name") + 1]] = argv[argv.index("--type") + 1]
        return Completed(0, "", "")

    def call(self, argv):
        self.calls.append(list(argv))
        return 7

    def http(self, url, *, data=None, headers=None, timeout=10):
        self.http_calls.append((url, data, dict(headers or {}), timeout))
        return self.http_response

    def sleep(self, seconds):
        self.slept += seconds

    # -- helpers --
    def matching(self, *prefix):
        return [c for c in self.calls if tuple(c[:len(prefix)]) == prefix]


AGENT_YAML = """\
name: alpha
display_name: Alpha agent
image: logos-agent:0.23.1
soul: souls/general/soul.md
policy: infra/agent-image/policy.yaml
providers: [github]
timezone: Europe/London
model:
  provider: lmstudio
  base_url: http://10.0.0.5:1234/v1
  default: some/model
  context_length: 65536
consolidation:
  enabled: true
  schedule: "0 3 * * *"
"""


@pytest.fixture
def repo(tmp_path):
    (tmp_path / "agents").mkdir()
    (tmp_path / "agents" / "alpha.yaml").write_text(AGENT_YAML)
    (tmp_path / "souls" / "general").mkdir(parents=True)
    (tmp_path / "souls" / "general" / "soul.md").write_text("You are Alpha.\n\n")
    (tmp_path / "souls" / "_shared").mkdir()
    (tmp_path / "souls" / "_shared" / "brain.md").write_text("Shared brain rules.\n")
    (tmp_path / "souls" / "_shared" / "judgement.md").write_text("Judgement rules.\n")
    (tmp_path / "infra" / "brain-template").mkdir(parents=True)
    jobs = tmp_path / "infra" / "agent-jobs"
    jobs.mkdir()
    (jobs / "brain_commit.sh").write_text("#!/bin/sh\n")
    (jobs / "brain_inbox_state.sh").write_text("#!/bin/sh\n")
    (jobs / "memory_keep.py").write_text("# keep\n")
    (jobs / "noticeboard_state.py").write_text("print('latest message 0')\n")
    (jobs / "noticeboard_peek.py").write_text("print('')\n")
    (jobs / "noticeboard_check.md").write_text("Noticeboard check.\n")
    (jobs / "noticeboard_urgent.py").write_text("print('')\n")
    (jobs / "weekly_digest.md").write_text("Weekly digest.\n")
    (jobs / "briefing_today.py").write_text("print('Weather: dry.')\n")
    (jobs / "morning_briefing.md").write_text("Morning briefing.\n")
    (jobs / "briefing_check.py").write_text("print('')\n")
    (jobs / "carry_monitor_state.py").write_text("print('')\n")
    (jobs / "changes_facts.py").write_text("# facts\n")
    (jobs / "changes_check.py").write_text("# check\n")
    (jobs / "changelog_book.py").write_text("# book\n")
    (jobs / "lists_mirror.py").write_text("# lists\n")
    (jobs / "vault_digest.py").write_text("# vault\n")
    (jobs / "mail_calendar_state.py").write_text("print('')\n")
    (jobs / "mail_calendar.md").write_text("Mail check.\n")
    (jobs / "plan_kinds_state.py").write_text("print('')\n")
    (jobs / "thread_summaries.py").write_text("print('')\n")
    (jobs / "plan_kinds.md").write_text("Plan kinds.\n")
    (jobs / "changes_summary.md").write_text("Daily changes.\n")
    (jobs / "rerun_after_outage.py").write_text("print('')\n")
    (jobs / "model_watch.py").write_text("print('')\n")
    plugin = tmp_path / "infra" / "agent-plugins" / "logos-waitlist"
    plugin.mkdir(parents=True)
    (plugin / "plugin.yaml").write_text("name: logos-waitlist\n")
    (plugin / "__init__.py").write_text("def register(ctx):\n    pass\n")
    (plugin.parent / "logos_note.py").write_text("def from_logos(text):\n    return text\n")
    (plugin.parent / "logos_parked.py").write_text("def report(home=''):\n    return 'off'\n")      # 9 Dec: what an agent tells Logos it parked
    voice_plugin = tmp_path / "infra" / "agent-plugins" / "logos-voice"
    voice_plugin.mkdir(parents=True)
    (voice_plugin / "plugin.yaml").write_text("name: logos-voice\n")
    (voice_plugin / "__init__.py").write_text("def register(ctx):\n    pass\n")
    vo_plugin = tmp_path / "infra" / "agent-plugins" / "logos-verified-only"
    vo_plugin.mkdir(parents=True)
    (vo_plugin / "plugin.yaml").write_text("name: logos-verified-only\n")
    (vo_plugin / "__init__.py").write_text("def register(ctx):\n    pass\n")
    flat_plugin = tmp_path / "infra" / "agent-plugins" / "logos-matrix-flat"
    flat_plugin.mkdir(parents=True)
    (flat_plugin / "plugin.yaml").write_text("name: logos-matrix-flat\n")
    (flat_plugin / "__init__.py").write_text("def register(ctx):\n    pass\n")
    tt_plugin = tmp_path / "infra" / "agent-plugins" / "logos-turn-time"
    tt_plugin.mkdir(parents=True)
    (tt_plugin / "plugin.yaml").write_text("name: logos-turn-time\n")
    (tt_plugin / "__init__.py").write_text("def register(ctx):\n    pass\n")
    rx_plugin = tmp_path / "infra" / "agent-plugins" / "logos-reactions"
    rx_plugin.mkdir(parents=True)
    (rx_plugin / "plugin.yaml").write_text("name: logos-reactions\n")
    (rx_plugin / "__init__.py").write_text("def register(ctx):\n    pass\n")
    jl_plugin = tmp_path / "infra" / "agent-plugins" / "logos-job-limits"
    jl_plugin.mkdir(parents=True)
    (jl_plugin / "plugin.yaml").write_text("name: logos-job-limits\n")
    mb_plugin = tmp_path / "infra" / "agent-plugins" / "logos-media-batch"
    mb_plugin.mkdir(parents=True)
    (mb_plugin / "__init__.py").write_text("def register(ctx):\n    pass\n")
    (mb_plugin / "plugin.yaml").write_text("name: logos-media-batch\n")
    at_plugin = tmp_path / "infra" / "agent-plugins" / "logos-alert-text"
    at_plugin.mkdir(parents=True)
    (at_plugin / "__init__.py").write_text("def register(ctx):\n    pass\n")
    (at_plugin / "plugin.yaml").write_text("name: logos-alert-text\n")
    for extra in ("logos-vault", "logos-voice-tag", "logos-speaker-chat", "logos-speaker-say", "logos-rename", "logos-household-words", "logos-prefs", "logos-homelab", "logos-skills-library", "logos-fast-home", "logos-steer-guard", "logos-reply-mention", "logos-job-where", "logos-thread-memory", "logos-web-confirm", "logos-panel", "logos-buy-cards", "logos-origin", "logos-group-follow", "logos-data-fence"):
        d = tmp_path / "infra" / "agent-plugins" / extra
        d.mkdir(parents=True)
        (d / "__init__.py").write_text("def register(ctx):\n    pass\n")
        (d / "plugin.yaml").write_text(f"name: {extra}\n")
    (jl_plugin / "__init__.py").write_text("def register(ctx):\n    pass\n")
    (tmp_path / "souls" / "_shared" / "noticeboard.md").write_text("## The household noticeboard\n")
    (tmp_path / "souls" / "_shared" / "voice.md").write_text("# Voice notes\n")
    (jobs / "brain_index.py").write_text("# index\n")
    (jobs / "consolidate.md").write_text("Consolidate the inbox.\n")
    return tmp_path


def rt(repo, runner=None, env=None):
    # The machine's own settings (~/.config/logos: Docmost, the house, mail…) must not leak in: on the
    # server they exist, and tests that expect "not set up" failed there (21 Nov).
    return AgentRuntime(repo, runner or FakeRunner(),
                        env={"HOME": str(repo), "XDG_CONFIG_HOME": str(repo / ".test-config")} if env is None else env)


@pytest.fixture(autouse=True)
def _no_real_processes(monkeypatch):
    """Belt and braces: a test that reaches the real subprocess layer fails."""
    def boom(*a, **k):
        raise AssertionError("test tried to run a real process")
    monkeypatch.setattr(subprocess, "run", boom)
    monkeypatch.setattr(subprocess, "call", boom)
    monkeypatch.setattr(art.urllib.request, "urlopen", boom)


# ── phase parsing ────────────────────────────────────────────────────────────

class TestPhases:
    def test_parse_strips_ansi_and_reads_first_and_last_column(self):
        phases = art.parse_phases(LISTING)
        assert phases["gary"] == "Ready"
        assert phases["bench"] == "Provisioning"
        assert phases["bela"] == "Stopped"
        assert phases["broken"] == "Error"

    def test_phase_of_each_sandbox(self, repo):
        r = rt(repo, FakeRunner(LISTING))
        assert r.phase("gary") == "Ready"
        assert r.phase("bench") == "Provisioning"
        assert r.phase("nobody") == "Missing"
        assert r.runner.calls[0] == ["openshell", "sandbox", "list"]

    def test_name_must_match_exactly(self, repo):
        assert rt(repo, FakeRunner(LISTING)).phase("gre") == "Missing"

    def test_empty_or_failed_listing_is_missing(self, repo):
        assert rt(repo, FakeRunner("")).phase("gary") == "Missing"
        runner = FakeRunner(LISTING)
        runner.fail[("openshell", "sandbox", "list")] = Completed(1, "", "gateway unreachable")
        assert rt(repo, runner).phase("gary") == "Missing"


# ── definitions ──────────────────────────────────────────────────────────────

class TestLoad:
    def test_loads_definition(self, repo):
        agent = rt(repo).load("alpha")
        assert agent["image"] == "logos-agent:0.23.1"
        assert "telegram" not in agent

    def test_local_yaml_is_deep_merged(self, repo):
        (repo / "agents" / "alpha.local.yaml").write_text(
            "matrix:\n  enabled: true\n  allowed_users: ['@a:x', '@b:x']\n"
            "model:\n  default: other/model\n"
            "providers: [anthropic]\n")
        agent = rt(repo).load("alpha")
        assert agent["matrix"] == {"enabled": True, "allowed_users": ['@a:x', '@b:x']}
        # nested mapping merged key by key: untouched keys survive
        assert agent["model"]["default"] == "other/model"
        assert agent["model"]["base_url"] == "http://10.0.0.5:1234/v1"
        # non-mapping values are replaced, not appended
        assert agent["providers"] == ["anthropic"]
        assert agent["name"] == "alpha"

    def test_empty_local_yaml_changes_nothing(self, repo):
        before = rt(repo).load("alpha")
        (repo / "agents" / "alpha.local.yaml").write_text("# nothing yet\n")
        assert rt(repo).load("alpha") == before

    def test_all_local_applies_to_every_agent_and_the_agents_own_file_wins(self, repo):
        (repo / "agents" / "all.local.yaml").write_text("model:\n  default: small/model\ntimezone: UTC\n")
        agent = rt(repo).load("alpha")
        assert agent["model"]["default"] == "small/model"
        assert agent["model"]["base_url"] == "http://10.0.0.5:1234/v1"      # the rest of the block is kept
        assert "all" not in rt(repo).defined() and "all.local" not in rt(repo).defined()
        (repo / "agents" / "alpha.local.yaml").write_text("timezone: Europe/Paris\n")
        assert rt(repo).load("alpha")["timezone"] == "Europe/Paris"

    def test_missing_definition(self, repo):
        with pytest.raises(AgentRuntimeError, match="no agent definition at .*nope.yaml"):
            rt(repo).load("nope")

    def test_defined_skips_local_files(self, repo):
        (repo / "agents" / "alpha.local.yaml").write_text("{}\n")
        (repo / "agents" / "beta.yaml").write_text("name: beta\n")
        assert rt(repo).defined() == ["alpha", "beta"]

    def test_merge_helper(self):
        base = {"a": {"x": 1, "y": 2}, "b": [1], "c": "keep"}
        art.merge(base, {"a": {"y": 3, "z": 4}, "b": [2], "d": {"new": True}})
        assert base == {"a": {"x": 1, "y": 3, "z": 4}, "b": [2], "c": "keep", "d": {"new": True}}


# ── volumes and files ────────────────────────────────────────────────────────

class TestVolumes:
    def test_names(self):
        assert art.volumes("alpha") == ("logos-home-alpha", "logos-brain-alpha")

    def test_fresh_volume_is_created_labelled_and_chowned(self, repo):
        runner = FakeRunner()
        rt(repo, runner).ensure_volume("logos-home-alpha")
        assert runner.calls == [
            ["docker", "volume", "inspect", "logos-home-alpha"],
            ["docker", "volume", "create",
             "--label", "openshell.ai/sandbox-attachable=true",
             "--label", "openshell.ai/sandbox-attachable-workspace=default", "logos-home-alpha"],
            ["docker", "run", "--rm", "-v", "logos-home-alpha:/v", "alpine:3", "chown", "10000:10000", "/v"],
        ]

    def test_existing_volume_is_left_alone(self, repo):
        runner = FakeRunner(volumes=["logos-home-alpha"])
        rt(repo, runner).ensure_volume("logos-home-alpha")
        assert runner.calls == [["docker", "volume", "inspect", "logos-home-alpha"]]

    def test_vault_seeding_pipes_template_into_git_helper(self, repo):
        runner = FakeRunner()
        rt(repo, runner).ensure_vault("logos-brain-alpha")
        tar, seed = runner.calls
        assert tar == ["tar", "-C", str(repo / "infra" / "brain-template"), "-c", "."]
        assert seed[:9] == ["docker", "run", "--rm", "-i", "--entrypoint", "sh",
                            "-v", "logos-brain-alpha:/v", "alpine/git:latest"]
        assert runner.inputs[1] == b"TARBYTES"
        script = seed[-1]
        assert '[ -e "/v/$f" ] ||' in script          # never overwrites
        assert "git init -q -b main ." in script
        assert "chown -R 10000:10000 /v" in script

    def test_vault_seeding_failure(self, repo):
        runner = FakeRunner()
        runner.fail[("docker", "run")] = Completed(1, b"", b"no space left")
        with pytest.raises(AgentRuntimeError, match="could not seed the brain volume:\nno space left"):
            rt(repo, runner).ensure_vault("logos-brain-alpha")

    def test_put_writes_through_helper(self, repo):
        runner = FakeRunner()
        rt(repo, runner).put("logos-home-alpha", ".env", "A=1\n", mode="0600")
        (cmd,) = runner.calls
        assert cmd[:8] == ["docker", "run", "--rm", "-i", "-v", "logos-home-alpha:/v", "alpine:3", "sh"]
        assert "cat > /v/.env" in cmd[-1] and "chmod 0600 /v/.env" in cmd[-1]
        assert runner.inputs == ["A=1\n"]

    def test_failed_command_raises_with_ansi_stripped(self, repo):
        runner = FakeRunner()
        runner.fail[("docker", "run")] = Completed(125, "", "\x1b[31mdaemon down\x1b[0m")
        with pytest.raises(AgentRuntimeError) as e:
            rt(repo, runner).put("v", "f", "x")
        assert str(e.value) == "command failed: docker run --rm -i ...\ndaemon down"


# ── env file ─────────────────────────────────────────────────────────────────

def _env(text):
    return dict(l.split("=", 1) for l in text.splitlines())


class TestEnvFile:
    def test_fresh_env(self, repo):
        r = rt(repo)
        env = _env(r.env_file(r.load("alpha"), "logos-home-alpha"))
        assert env["TZ"] == env["HERMES_TIMEZONE"] == "Europe/London"
        assert env["GATEWAY_ALLOW_ALL_USERS"] == "false"
        assert len(env["API_SERVER_KEY"]) >= 32
        assert "TELEGRAM_BOT_TOKEN" not in env

    def test_existing_secrets_are_kept(self, repo):
        runner = FakeRunner(files={("logos-home-alpha", ".env"):
                                   "# comment\nAPI_SERVER_KEY=keepme\nANTHROPIC_API_KEY=sk-x\n"
                                   "TELEGRAM_BOT_TOKEN=old\nTELEGRAM_ALLOWED_USERS=1\nTELEGRAM_HOME_CHANNEL=1\n"})
        r = rt(repo, runner)
        text = r.env_file(r.load("alpha"), "logos-home-alpha")
        env = _env(text)
        assert env["API_SERVER_KEY"] == "keepme"
        assert env["ANTHROPIC_API_KEY"] == "sk-x"
        # Telegram is gone: whatever an older `up` stored for it is dropped, the token included
        assert not [k for k in env if k.startswith("TELEGRAM_")]
        assert text.splitlines() == sorted(text.splitlines())

# ── model ────────────────────────────────────────────────────────────────────

class TestEnsureModel:
    MODEL = {"provider": "lmstudio", "base_url": "http://10.0.0.5:1234/v1",
             "default": "some/model", "context_length": 65536}

    def test_other_providers_make_no_calls(self, repo):
        runner = FakeRunner()
        rt(repo, runner).ensure_model({**self.MODEL, "provider": "anthropic"})
        assert runner.http_calls == []

    def test_already_loaded(self, repo):
        runner = FakeRunner()
        runner.http_response = json.dumps({"data": [
            {"id": "some/model", "state": "loaded", "loaded_context_length": 65536}]}).encode()
        rt(repo, runner).ensure_model(self.MODEL)
        assert [c[0] for c in runner.http_calls if not c[0].endswith("/running")] == ["http://10.0.0.5:1234/api/v0/models"]

    def test_ensure_model_accepts_a_larger_loaded_window(self, repo):
        runner = FakeRunner()
        runner.http_response = json.dumps({"data": [
            {"id": "some/model", "state": "loaded", "loaded_context_length": 131072}]}).encode()
        rt(repo, runner).ensure_model(self.MODEL)
        assert [c[0] for c in runner.http_calls if not c[0].endswith("/running")] == ["http://10.0.0.5:1234/api/v0/models"]

    def test_loads_when_missing(self, repo, capsys):
        runner = FakeRunner()
        rt(repo, runner).ensure_model(self.MODEL)
        calls = [c for c in runner.http_calls if not c[0].endswith("/running")]   # the server-kind probe
        url, data, headers, timeout = calls[1]
        assert url == "http://10.0.0.5:1234/api/v1/models/load"
        assert json.loads(data) == {"model": "some/model", "context_length": 65536}
        assert headers == {"Content-Type": "application/json"} and timeout == 600
        assert "loaded some/model in LM Studio" in capsys.readouterr().out

    def test_unreachable_is_only_a_warning(self, repo, capsys):
        runner = FakeRunner()
        runner.http = lambda *a, **k: (_ for _ in ()).throw(OSError("refused"))
        rt(repo, runner).ensure_model(self.MODEL)
        assert "warning: could not check or load the model" in capsys.readouterr().err

    @staticmethod
    def _not_found(url, **k):
        import urllib.error
        raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)

    def test_plain_llama_cpp_is_a_one_line_note(self, repo, capsys):
        # No /running and no /api/v0 (llama-server on its own, clean install 12 Dec): nothing to load, no warning.
        art._sibling("local_models")._kinds.clear()
        runner = FakeRunner()
        runner.http = self._not_found
        rt(repo, runner).ensure_model({**self.MODEL, "base_url": "http://192.0.2.40:8081/v1"})
        out = capsys.readouterr()
        assert out.err == ""
        assert "is not LM Studio or llama-swap, so nothing is loaded" in out.out

    def test_llama_swap_without_the_model_names_the_fix(self, repo, capsys):
        art._sibling("local_models")._kinds.clear()
        runner = FakeRunner()

        def http(url, **k):
            if url.endswith("/running"):
                return b'{"running": []}'
            if url.endswith("/v1/models"):
                return b'{"data": [{"id": "served-model"}]}'
            return self._not_found(url)
        runner.http = http
        rt(repo, runner).ensure_model({**self.MODEL, "base_url": "http://192.0.2.41:8080/v1"})
        assert "llama-swap serves no model called 'some/model'" in capsys.readouterr().err


# ── create / delete / up ─────────────────────────────────────────────────────

class TestCreate:
    def test_create_argv(self, repo):
        r = rt(repo)
        argv = r.create_argv("alpha", r.load("alpha"))
        mounts = argv[argv.index("--driver-config-json") + 1]
        assert argv == [
            "openshell", "sandbox", "create", "--name", "alpha", "--no-tty", "--detach",
            "--restart-policy", "always",
            "--from", "logos-agent:0.23.1",
            "--policy", str(repo / "infra/agent-image/policy.yaml"),
            "--driver-config-json", mounts,
            "--provider", "github",
            "--cpu", "2", "--memory", "2Gi",
            "--", "sh", "-c", art._sibling("agent_secrets").START_HOOK + art.START,
        ]
        small = r.create_argv("alpha", {**r.load("alpha"), "resources": {"memory": "1Gi"}})
        assert small[small.index("--cpu") + 1] == "2" and small[small.index("--memory") + 1] == "1Gi"
        assert json.loads(mounts) == {"docker": {"mounts": [
            {"type": "volume", "source": "logos-home-alpha", "target": "/opt/data", "read_only": False},
            {"type": "volume", "source": "logos-brain-alpha", "target": "/opt/data/brain", "read_only": False},
        ]}}

    POLICY = """\
version: 1
network_policies:
  lm_studio:
    endpoints:
      - host: 192.0.2.117
        port: 1234
        protocol: rest
        allowed_ips: [192.0.2.117/32]
    binaries:
      - path: /opt/hermes/tools/python-*/bin/python3*
"""

    def _with_policy(self, repo):
        path = repo / "infra/agent-image/policy.yaml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.POLICY)
        return path

    def test_policy_is_rendered_for_the_agents_model_address(self, repo):
        self._with_policy(repo)
        r = rt(repo)
        agent = r.load("alpha")
        out = r.policy_path("alpha", agent)
        assert out == repo / ".rendered" / "alpha.policy.yaml"
        rendered = yaml.safe_load(out.read_text())["network_policies"]
        assert rendered["lm_studio"]["endpoints"] == [
            {"host": "10.0.0.5", "port": 1234, "protocol": "rest", "allowed_ips": ["10.0.0.5/32"]}]
        assert rendered["lm_studio"]["binaries"] == [{"path": "/opt/hermes/tools/python-*/bin/python3*"}]
        assert "telegram" not in rendered
        assert str(out) in r.create_argv("alpha", agent)

    def test_policy_is_used_as_is_when_the_address_already_matches(self, repo):
        src = self._with_policy(repo)
        r = rt(repo)
        agent = r.load("alpha")
        agent["model"]["base_url"] = "http://192.0.2.117:1234/v1"
        assert r.policy_path("alpha", agent) == src
        assert not (repo / ".rendered").exists()

    def test_a_model_that_can_see_gets_photos_as_images(self, repo):
        self._with_policy(repo)
        r = rt(repo)
        agent = r.load("alpha")
        assert "supports_vision" not in yaml.safe_load(r.config_text("alpha", agent))["model"]
        agent["model"]["vision"] = True
        agent["model"]["gateway"] = True
        assert yaml.safe_load(r.config_text("alpha", agent))["model"]["supports_vision"] is True

    def test_policy_for_a_hostname_drops_the_ip_pin(self, repo):
        self._with_policy(repo)
        r = rt(repo)
        agent = r.load("alpha")
        agent["model"]["base_url"] = "https://models.example.internal/v1"
        ep = yaml.safe_load(r.policy_path("alpha", agent).read_text())["network_policies"]["lm_studio"]["endpoints"][0]
        assert ep == {"host": "models.example.internal", "port": 443, "protocol": "rest"}

    def test_gateway_mode_points_hermes_and_the_policy_at_the_gateway(self, repo):
        self._with_policy(repo)
        r = rt(repo)
        agent = r.load("alpha")
        agent["model"]["gateway"] = True
        cfg = yaml.safe_load(r.config_text("alpha", agent))
        assert cfg["model"] == {"default": "lm-studio/some/model", "provider": "custom",
                                "base_url": "http://172.17.0.1:8089/v1", "key_env": "LOGOS_MODEL_KEY",
                                "context_length": 65536}
        ep = yaml.safe_load(r.policy_path("alpha", agent).read_text())["network_policies"]["lm_studio"]["endpoints"][0]
        assert (ep["host"], ep["port"], ep["allowed_ips"]) == ("172.17.0.1", 8089, ["172.17.0.1/32"])
        assert "access" not in ep and ep["rules"] == [
            {"allow": {"method": "GET", "path": "/v1/**"}}, {"allow": {"method": "POST", "path": "/v1/**"}}]
        env = r.env_file(agent, "logos-home-alpha")
        assert "LOGOS_MODEL_KEY=sk-bf-" in env
        assert "LOGOS_MODEL_KEY" not in r.env_file(r.load("alpha"), "logos-home-alpha")

    def test_a_chat_is_summarised_at_four_fifths_of_the_context(self, repo):
        # hermes ``compression.threshold`` (11 Dec): at its 0.5 a ~50k fixed prompt left 10-15k of conversation.
        r = rt(repo)
        cfg = yaml.safe_load(r.config_text("alpha", r.load("alpha")))
        assert cfg["compression"] == {"threshold": 0.8} and cfg["compression"]["threshold"] == art.COMPRESS_AT

    def test_chat_settings_for_matrix(self, repo):
        r = rt(repo)
        agent = {**r.load("alpha"), "matrix": {"enabled": True}}
        cfg = yaml.safe_load(r.config_text("alpha", agent))
        assert cfg["platforms"] == {"matrix": {"gateway_restart_notification": False,
                                              "extra": {"cron_continuable_surface": "in_channel"}}}  # no "Hermes —" threads
        assert cfg["display"] == {"platforms": {
            "matrix": {"tool_progress": "log", "interim_assistant_messages": False}},   # answers only
            "busy_input_mode": "queue",                       # a second message waits, never cuts the first off
            "busy_ack_enabled": False}                        # no "Steered into current run" / /busy tip in the chat
        assert "platforms" not in yaml.safe_load(r.config_text("alpha", r.load("alpha")))

    def test_an_agent_may_steer_a_follow_up_into_the_run_but_never_interrupt(self, repo):
        r = rt(repo)
        base = {**r.load("alpha"), "matrix": {"enabled": True}}
        mode = lambda a: yaml.safe_load(r.config_text("alpha", a))["display"]["busy_input_mode"]
        assert mode(base) == "queue" and mode({**base, "busy_input_mode": "steer"}) == "steer"
        for bad in ("interrupt", "nonsense"):          # interrupt cancelled the running request (20 Nov)
            with pytest.raises(AgentRuntimeError, match="busy_input_mode"):
                mode({**base, "busy_input_mode": bad})

    def test_streaming_is_a_switch_per_agent_off_unless_set(self, repo):
        # docs/streaming.md: the answer is written into the chat as it comes, by edits of one message.
        r = rt(repo)
        base = {**r.load("alpha"), "matrix": {"enabled": True}}
        cfg = lambda a: yaml.safe_load(r.config_text("alpha", a))
        off = cfg(base)
        assert "streaming" not in off and cfg({**base, "streaming": False}) == off     # nothing changes without it
        on = cfg({**base, "streaming": True})
        # Few edits (each is a whole encrypted event): one every 1.5 s at most, and hermes's "long enough, edit
        # now" rule (which fires on every pass once an answer is past it) out of reach. No cursor character.
        assert on["streaming"] == {"enabled": True, "transport": "edit", "edit_interval": 1.5,
                                   "buffer_threshold": 1_000_000, "cursor": ""}
        assert on["streaming"]["edit_interval"] >= 1 and on["streaming"]["buffer_threshold"] > 100_000
        assert on["display"]["platforms"] == {
            "matrix": {"tool_progress": "log", "interim_assistant_messages": False,    # as without it
                       "show_reasoning": False},                                       # no thinking text in the chat
            "api_server": {"streaming": False}}                                        # the house speaker's path: as before
        rest = lambda c: {k: v for k, v in c.items() if k not in ("streaming", "display")}
        assert rest(on) == rest(off) and on["display"]["busy_input_mode"] == "queue"
        assert "streaming" not in cfg({**r.load("alpha"), "streaming": True})          # no Matrix chat, nothing to stream into
        for bad in ("yes", 1, "true"):
            with pytest.raises(AgentRuntimeError, match="streaming must be true or false"):
                cfg({**base, "streaming": bad})

    def test_telegram_is_refused(self, repo):
        (repo / "agents" / "alpha.local.yaml").write_text("telegram:\n  enabled: true\n")
        with pytest.raises(AgentRuntimeError, match="Telegram is no longer supported"):
            rt(repo).up("alpha")

    def test_mail_on_the_household_agent_is_refused(self, repo):
        (repo / "agents" / "alpha.local.yaml").write_text(
            "role: household\nmail:\n  enabled: true\n  person: alex\n")
        with pytest.raises(AgentRuntimeError, match="household agent never reads email"):
            rt(repo).up("alpha")

    POLICY_NB = POLICY + """\
  noticeboard:
    endpoints:
      - host: 192.0.2.1
        port: 8090
        allowed_ips: [192.0.2.1/32]
"""

    def test_noticeboard_token_config_and_policy(self, repo):
        path = repo / "infra/agent-image/policy.yaml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.POLICY_NB)
        r = rt(repo)
        plain = r.load("alpha")
        # not on the noticeboard: no token, no MCP server, and the rule is removed
        assert "LOGOS_NOTICEBOARD_TOKEN" not in r.env_file(plain, "logos-home-alpha")
        assert "mcp_servers" not in yaml.safe_load(r.config_text("alpha", plain, "tok"))
        assert "noticeboard" not in yaml.safe_load(r.policy_path("alpha", plain).read_text())["network_policies"]
        on = {**plain, "noticeboard": True}
        assert "LOGOS_NOTICEBOARD_TOKEN=" in r.env_file(on, "logos-home-alpha")
        cfg = yaml.safe_load(r.config_text("alpha", on, "tok"))
        assert cfg["mcp_servers"] == {"noticeboard": {
            "url": "http://172.17.0.1:8090/mcp", "headers": {"Authorization": "Bearer tok"}}}
        ep = yaml.safe_load(r.policy_path("alpha", on).read_text())["network_policies"]["noticeboard"]["endpoints"][0]
        assert (ep["host"], ep["port"], ep["allowed_ips"]) == ("172.17.0.1", 8090, ["172.17.0.1/32"])

    POLICY_WEATHER = """
version: 1
network_policies:
  lm_studio:
    endpoints:
      - {host: 10.0.0.5, port: 1234, allowed_ips: [10.0.0.5/32]}
  web:
    endpoints:
      - {host: 192.0.2.1, port: 8096, protocol: mcp, allowed_ips: [192.0.2.1/32]}
  weather:
    endpoints:
      - host: 192.0.2.1
        port: 8097
        protocol: rest
        allowed_ips: [192.0.2.1/32]
        rules:
          - allow: {method: GET, path: /weather}
"""

    def test_weather_url_and_policy_only_with_the_web_reader(self, repo):
        path = repo / "infra/agent-image/policy.yaml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.POLICY_WEATHER)
        r = rt(repo)
        plain = r.load("alpha")
        assert "LOGOS_WEATHER_URL" not in r.env_file(plain, "logos-home-alpha")
        rules = yaml.safe_load(r.policy_path("alpha", plain).read_text())["network_policies"]
        assert "weather" not in rules and "web" not in rules
        on = {**plain, "web": {"enabled": True}}
        assert "LOGOS_WEATHER_URL=http://172.17.0.1:8097/weather" in r.env_file(on, "logos-home-alpha")
        ep = yaml.safe_load(r.policy_path("alpha", on).read_text())["network_policies"]["weather"]["endpoints"][0]
        assert (ep["host"], ep["port"], ep["allowed_ips"]) == ("172.17.0.1", 8097, ["172.17.0.1/32"])
        assert ep["rules"] == [{"allow": {"method": "GET", "path": "/weather"}}]

    def test_speaking_up_on_the_speaker_only_for_agents_on_it(self, repo, monkeypatch):
        # Voice V3.1: the token, the dashboard address and the one sandbox rule (gateway/speaker_say.py).
        path = repo / "infra/agent-image/policy.yaml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.POLICY_WEATHER + """
  speaker_say:
    endpoints:
      - host: 192.0.2.1
        port: 8091
        protocol: rest
        enforcement: enforce
        allowed_ips: [192.0.2.1/32]
        rules:
          - allow: {method: POST, path: /api/v2/speaker/say}
""")
        r = rt(repo)
        plain = r.load("alpha")
        env = r.env_file(plain, "logos-home-alpha")
        assert "LOGOS_SPEAKER_SAY_TOKEN" not in env and "LOGOS_SPEAKER_SAY_URL" not in env
        assert "speaker_say" not in yaml.safe_load(r.policy_path("alpha", plain).read_text())["network_policies"]
        on = {**plain, "speaker_name": "Juno"}
        env = _env(r.env_file(on, "logos-home-alpha"))
        from gateway import speaker_say
        assert speaker_say.valid("alpha", env["LOGOS_SPEAKER_SAY_TOKEN"], r.env)
        assert env["LOGOS_SPEAKER_SAY_URL"].endswith(":8091/api/v2/speaker/say") and env["LOGOS_AGENT_NAME"] == "alpha"
        ep = yaml.safe_load(r.policy_path("alpha", on).read_text())["network_policies"]["speaker_say"]["endpoints"][0]
        assert ep["port"] == 8091 and ep["rules"] == [{"allow": {"method": "POST", "path": "/api/v2/speaker/say"}}]
        (repo / "souls/_shared/speaker.md").write_text("Use say_on_speaker.\n")
        assert "say_on_speaker" in r.soul_text(on) and "say_on_speaker" not in r.soul_text(plain)

    def test_the_models_catalogue_rule_opens_one_path_on_the_dashboard(self, repo):
        # hermes's models.dev catalogue comes from Logos's copy (gateway/models_catalogue.py), never models.dev.
        path = repo / "infra/agent-image/policy.yaml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.POLICY_WEATHER + """
  models_catalogue:
    endpoints:
      - host: 192.0.2.1
        port: 8091
        protocol: rest
        enforcement: enforce
        allowed_ips: [192.0.2.1/32]
        rules:
          - allow: {method: GET, path: /api/v2/models-dev/api.json}
""")
        r = rt(repo)
        ep = yaml.safe_load(r.policy_path("alpha", r.load("alpha")).read_text())["network_policies"]["models_catalogue"]["endpoints"][0]
        assert (ep["host"], ep["port"], ep["allowed_ips"]) == ("172.17.0.1", 8091, ["172.17.0.1/32"])
        assert ep["rules"] == [{"allow": {"method": "GET", "path": "/api/v2/models-dev/api.json"}}]
        cfg = yaml.safe_load(r.config_text("alpha", r.load("alpha")))
        assert cfg["models_dev"] == {"url": "http://172.17.0.1:8091/api/v2/models-dev/api.json"}
        # The tracked policy has the rule, and nothing in it names models.dev.
        tracked = (Path(__file__).resolve().parents[2] / "infra/agent-image/policy.yaml").read_text()
        assert "path: /api/v2/models-dev/api.json" in tracked and "host: models.dev" not in tracked

    POLICY_WEB = """
version: 1
network_policies:
  lm_studio:
    endpoints:
      - {host: 10.0.0.5, port: 1234, allowed_ips: [10.0.0.5/32]}
  web:
    endpoints:
      - host: 192.0.2.1
        port: 8096
        protocol: mcp
        allowed_ips: [192.0.2.1/32]
        rules:
          - allow: {method: tools/list}
          - allow: {method: tools/call, tool: {any: [search_web, add_private_name, file_request]}}
  weather:
    endpoints:
      - {host: 192.0.2.1, port: 8097, protocol: rest, allowed_ips: [192.0.2.1/32]}
"""

    def test_household_reaches_the_reader_for_file_request_only(self, repo):
        path = repo / "infra/agent-image/policy.yaml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.POLICY_WEB)
        (repo / "souls/_shared/requests.md").write_text("## Noting feature requests\n")
        (repo / "souls/_shared/changes.md").write_text("## What changed\n")
        r = rt(repo)
        house = {**r.load("alpha"), "role": "household", "changes": {"enabled": True}}
        rules = yaml.safe_load(r.policy_path("alpha", house).read_text())["network_policies"]
        assert "weather" not in rules
        assert rules["web"]["endpoints"][0]["rules"][-1] == {"allow": {"method": "tools/call",
                                                                       "tool": {"any": ["weather", "file_request", "recent_changes",
                                                                       "search_docs", "read_doc", "list_docs"]}}}
        assert [x["allow"]["method"] for x in rules["web"]["endpoints"][0]["rules"]].count("tools/call") == 1
        cfg = yaml.safe_load(r.config_text("alpha", house, changes_token="th"))
        assert cfg["mcp_servers"]["logos_web"]["headers"] == {"Authorization": "Bearer th"}
        assert "Noting feature requests" in r.soul_text(house) and "## What changed" in r.soul_text(house)
        person = {**r.load("alpha"), "web": {"enabled": True}}
        rules = yaml.safe_load(r.policy_path("alpha", person).read_text())["network_policies"]
        assert rules["web"]["endpoints"][0]["rules"][1]["allow"]["tool"]["any"] == [
            "search_web", "add_private_name", "file_request"]
        plain = r.load("alpha")
        assert "web" not in yaml.safe_load(r.policy_path("alpha", plain).read_text())["network_policies"]
        assert "Noting feature requests" not in r.soul_text(plain)

    def test_docs_instructions_only_where_docs_are_set_up(self, repo):
        (repo / "souls/_shared/docs.md").write_text("## The homelab docs\n")
        house = {**rt(repo).load("alpha"), "role": "household", "changes": {"enabled": True}}
        assert "homelab docs" not in rt(repo).soul_text(house)              # no Docmost read roots here
        cfgdir = repo / "xdg" / "logos"
        cfgdir.mkdir(parents=True)
        (cfgdir / "docmost").write_text("DOCMOST_URL=https://docs.example\nDOCMOST_READ_ROOTS=r1\n")
        r = rt(repo, env={"XDG_CONFIG_HOME": str(repo / "xdg")})
        assert "## The homelab docs" in r.soul_text(house)
        assert "homelab docs" not in r.soul_text(r.load("alpha"))            # no reader, no docs

    POLICY_HOUSE = """
version: 1
network_policies:
  lm_studio:
    endpoints:
      - {host: 10.0.0.5, port: 1234, allowed_ips: [10.0.0.5/32]}
  house:
    endpoints:
      - host: 192.0.2.1
        port: 8098
        protocol: mcp
        allowed_ips: [192.0.2.1/32]
        rules:
          - allow: {method: tools/list}
          - allow: {method: tools/call, tool: {any: [list_lights, set_lights, list_scenes, activate_scene]}}
"""

    POLICY_ALERTS = """
version: 1
network_policies:
  lm_studio:
    endpoints:
      - {host: 10.0.0.5, port: 1234, allowed_ips: [10.0.0.5/32]}
  homelab_alerts:
    endpoints:
      - host: 192.0.2.1
        port: 8102
        protocol: mcp
        allowed_ips: [192.0.2.1/32]
        rules:
          - allow: {method: tools/list}
"""

    def test_homelab_alerts_only_for_the_household_agent(self, repo):
        path = repo / "infra/agent-image/policy.yaml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.POLICY_ALERTS)
        (repo / "souls/_shared/alerts.md").write_text("## The homelab's alerts\n")
        r = rt(repo)
        base = r.load("alpha")
        # A person's agent never gets it, even when its definition asks; nor the household without the switch.
        for agent in (base, {**base, "homelab_alerts": {"enabled": True}}, {**base, "role": "household"}):
            assert "LOGOS_HOMELAB_ALERTS_TOKEN" not in r.env_file(agent, "logos-home-alpha")
            assert "homelab_alerts" not in (yaml.safe_load(r.config_text("alpha", agent, alerts_token="ta")).get("mcp_servers") or {})
            assert "homelab_alerts" not in yaml.safe_load(r.policy_path("alpha", agent).read_text())["network_policies"]
            assert "homelab's alerts" not in r.soul_text(agent)
        house = {**base, "role": "household", "homelab_alerts": {"enabled": True}}
        assert "LOGOS_HOMELAB_ALERTS_TOKEN=" in r.env_file(house, "logos-home-alpha")
        cfg = yaml.safe_load(r.config_text("alpha", house, alerts_token="ta"))
        assert cfg["mcp_servers"]["homelab_alerts"] == {"url": "http://172.17.0.1:8102/mcp",
                                                        "headers": {"Authorization": "Bearer ta"}}
        assert "homelab's alerts" in r.soul_text(house)
        ep = yaml.safe_load(r.policy_path("alpha", house).read_text())["network_policies"]["homelab_alerts"]["endpoints"][0]
        assert (ep["host"], ep["port"], ep["allowed_ips"]) == ("172.17.0.1", 8102, ["172.17.0.1/32"])
        assert ep["rules"][-1] == {"allow": {"method": "tools/call", "tool": {"any": ["recent_alerts", "alert_history"]}}}

    POLICY_MAIL = """
version: 1
network_policies:
  lm_studio:
    endpoints:
      - {host: 10.0.0.5, port: 1234, allowed_ips: [10.0.0.5/32]}
  mail:
    endpoints:
      - host: 192.0.2.1
        port: 8099
        protocol: mcp
        allowed_ips: [192.0.2.1/32]
        rules:
          - allow: {method: tools/list}
"""

    def test_mail_only_for_an_agent_with_a_person(self, repo):
        path = repo / "infra/agent-image/policy.yaml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.POLICY_MAIL)
        (repo / "souls/_shared/mail.md").write_text("## Your person's email\n")
        r = rt(repo)
        base = r.load("alpha")
        for agent in (base, {**base, "mail": {"enabled": True}}, {**base, "mail": {"enabled": False, "person": "gary"}}):
            assert "LOGOS_MAIL_TOKEN" not in r.env_file(agent, "logos-home-alpha")
            assert "mail" not in (yaml.safe_load(r.config_text("alpha", agent, mail_token="tm")).get("mcp_servers") or {})
            assert "mail" not in yaml.safe_load(r.policy_path("alpha", agent).read_text())["network_policies"]
            assert "person's email" not in r.soul_text(agent)
        gary = {**base, "mail": {"enabled": True, "person": "gary"}}
        env = r.env_file(gary, "logos-home-alpha")
        assert "LOGOS_MAIL_TOKEN=" in env and "LOGOS_MAIL_URL=http://172.17.0.1:8099/mcp" in env
        cfg = yaml.safe_load(r.config_text("alpha", gary, mail_token="tm"))
        assert cfg["mcp_servers"]["mail"] == {"url": "http://172.17.0.1:8099/mcp", "headers": {"Authorization": "Bearer tm"}}
        ep = yaml.safe_load(r.policy_path("alpha", gary).read_text())["network_policies"]["mail"]["endpoints"][0]
        assert (ep["host"], ep["port"]) == ("172.17.0.1", 8099)
        assert ep["rules"][-1] == {"allow": {"method": "tools/call", "tool": {"any": [
            "mail_new", "mail_needs_reply", "mail_no_reply", "mail_search", "mail_read", "mail_thread", "mail_for_calendar",
            "mail_calendar_done", "mail_save_draft"]}}}   # read, and save a draft: nothing that sends
        assert "## Your person's email" in r.soul_text(gary)

    def test_house_only_when_the_definition_asks(self, repo):
        path = repo / "infra/agent-image/policy.yaml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.POLICY_HOUSE)
        (repo / "souls/_shared/house.md").write_text("## The lights\n")
        r = rt(repo)
        base = r.load("alpha")
        # Only with house on: the household agent, or a person's agent (Gary and 19 Nov).
        for agent in (base, {**base, "role": "household"}, {**base, "house": {"enabled": False}}):
            assert "LOGOS_HOUSE_TOKEN" not in r.env_file(agent, "logos-home-alpha")
            assert "house" not in (yaml.safe_load(r.config_text("alpha", agent, house_token="th")).get("mcp_servers") or {})
            assert "house" not in yaml.safe_load(r.policy_path("alpha", agent).read_text())["network_policies"]
            assert "The lights" not in r.soul_text(agent)
        person = {**base, "house": {"enabled": True}}
        assert "LOGOS_HOUSE_TOKEN=" in r.env_file(person, "logos-home-alpha") and "The lights" in r.soul_text(person)
        assert "About this home" not in r.soul_text(person)
        cfgdir = repo / "xdg" / "logos"
        cfgdir.mkdir(parents=True)
        (cfgdir / "house-notes.md").write_text("The bathroom lamp is often off at the wall.\n")
        noted = rt(repo, env={"XDG_CONFIG_HOME": str(repo / "xdg")})
        assert "### About this home's lights\n\nThe bathroom lamp is often off at the wall." in noted.soul_text(person)
        assert "About this home" not in noted.soul_text(base)
        house = {**base, "role": "household", "house": {"enabled": True}}
        assert "LOGOS_HOUSE_TOKEN=" in r.env_file(house, "logos-home-alpha")
        cfg = yaml.safe_load(r.config_text("alpha", house, house_token="th"))
        assert cfg["mcp_servers"]["house"] == {"url": "http://172.17.0.1:8098/mcp",
                                               "headers": {"Authorization": "Bearer th"}}
        assert "The lights" in r.soul_text(house)
        ep = yaml.safe_load(r.policy_path("alpha", house).read_text())["network_policies"]["house"]["endpoints"][0]
        assert (ep["host"], ep["port"], ep["allowed_ips"]) == ("172.17.0.1", 8098, ["172.17.0.1/32"])
        assert ep["rules"][-1] == {"allow": {"method": "tools/call", "tool": {"any": [
            "list_lights", "set_lights", "list_scenes", "activate_scene"]}}}
        # Lights only: the scene tools are not let through the sandbox rule either.
        lights = {**house, "house": {"enabled": True, "domains": ["light"]}}
        ep = yaml.safe_load(r.policy_path("alpha", lights).read_text())["network_policies"]["house"]["endpoints"][0]
        assert ep["rules"][-1]["allow"]["tool"] == {"any": ["list_lights", "set_lights"]}
        # The shared lists: the list tools, the house URL for the copy, the lists rules and the copy job.
        lists = {**house, "house": {"enabled": True, "domains": ["light", "scene", "todo"]}}
        ep = yaml.safe_load(r.policy_path("alpha", lists).read_text())["network_policies"]["house"]["endpoints"][0]
        assert ep["rules"][-1]["allow"]["tool"]["any"][-7:] == [
            "list_items", "add_items", "change_item", "move_item", "tick_items", "remove_items", "create_list"]
        assert "LOGOS_HOUSE_URL=http://172.17.0.1:8098/mcp" in r.env_file(lists, "logos-home-alpha")
        assert art.uses_lists(lists) and not art.uses_lists(house)
        # The robot vacuum (4 Dec): `vacuum` in a definition is nothing until this machine has a robot set up.
        (repo / "souls/_shared/vacuum.md").write_text("## The hoover\n")
        robot = {**house, "house": {"enabled": True, "domains": ["light", "scene", "vacuum"]}}
        ep = yaml.safe_load(noted.policy_path("alpha", robot).read_text())["network_policies"]["house"]["endpoints"][0]
        assert ep["rules"][-1]["allow"]["tool"] == {"any": ["list_lights", "set_lights", "list_scenes", "activate_scene"]}
        assert "The hoover" not in noted.soul_text(robot)
        (cfgdir / "house-vacuum.json").write_text(json.dumps({"entity": "vacuum.example_robot", "presets": {
            "After dinner": {"rooms": ["Kitchen"], "mode": "hoover"}}}))
        (cfgdir / "house-vacuum.json").chmod(0o600)
        ep = yaml.safe_load(noted.policy_path("alpha", robot).read_text())["network_policies"]["house"]["endpoints"][0]
        assert ep["rules"][-1]["allow"]["tool"]["any"][-3:] == ["vacuum_status", "clean_rooms", "vacuum_control"]
        soul = noted.soul_text(robot)
        assert "## The hoover" in soul and "**After dinner**: Kitchen; hoover" in soul
        assert "The hoover" not in noted.soul_text(house) and "After dinner" not in noted.soul_text(house)   # not given `vacuum`

    def test_changes_token_url_and_policy_only_when_asked(self, repo):
        path = repo / "infra/agent-image/policy.yaml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.POLICY_WEATHER + """  changes:
    endpoints:
      - host: 192.0.2.1
        port: 8097
        protocol: rest
        allowed_ips: [192.0.2.1/32]
        rules:
          - allow: {method: GET, path: "/changes/**"}
""")
        r = rt(repo)
        plain = r.load("alpha")
        assert "LOGOS_CHANGES" not in r.env_file(plain, "logos-home-alpha")
        assert "changes" not in yaml.safe_load(r.policy_path("alpha", plain).read_text())["network_policies"]
        on = {**plain, "role": "household", "changes": {"enabled": True}}
        env = r.env_file(on, "logos-home-alpha")
        assert "LOGOS_CHANGES_URL=http://172.17.0.1:8097/changes" in env and "LOGOS_CHANGES_TOKEN=" in env
        assert "LOGOS_WEB_TOKEN" not in env                     # still no web search
        login = repo / ".test-config" / "logos" / "docmost"     # the changelog: the login stays on the host
        login.parent.mkdir(parents=True, exist_ok=True)
        login.write_text("DOCMOST_URL=https://docs.example\nDOCMOST_EMAIL=a@example.org\nDOCMOST_PASSWORD=pw-secret\n")
        env = r.env_file(on, "logos-home-alpha")
        assert "DOCMOST" not in env and "pw-secret" not in env
        rules = yaml.safe_load(r.policy_path("alpha", on).read_text())["network_policies"]
        assert "weather" not in rules
        assert rules["web"]["endpoints"][0]["rules"][-1]["allow"]["tool"] == {"any": art.HOUSEHOLD_READER_TOOLS}
        ep = rules["changes"]["endpoints"][0]
        assert (ep["host"], ep["port"]) == ("172.17.0.1", 8097)
        assert ep["rules"] == [{"allow": {"method": "GET", "path": "/changes/**"}},
                               {"allow": {"method": "POST", "path": "/changelog"}}]   # the changelog page

    POLICY_HEALTH = """
version: 1
network_policies:
  lm_studio:
    endpoints:
      - {host: 192.0.2.117, port: 1234, allowed_ips: [192.0.2.117/32]}
  model_health:
    endpoints:
      - {host: 192.0.2.1, port: 8094, protocol: rest, allowed_ips: [192.0.2.1/32],
         rules: [{allow: {method: GET, path: /guard/health}}]}
"""

    def test_model_health_url_and_rule_only_behind_the_gateway(self, repo):
        path = repo / "infra/agent-image/policy.yaml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.POLICY_HEALTH)
        r = rt(repo)
        plain = r.load("alpha")
        assert "LOGOS_MODEL_HEALTH_URL" not in r.env_file(plain, "logos-home-alpha")
        assert "model_health" not in yaml.safe_load(r.policy_path("alpha", plain).read_text())["network_policies"]
        gw = {**plain, "model": {**plain["model"], "gateway": True}}
        assert "LOGOS_MODEL_HEALTH_URL=http://172.17.0.1:8094/guard/health" in r.env_file(gw, "logos-home-alpha")
        ep = yaml.safe_load(r.policy_path("alpha", gw).read_text())["network_policies"]["model_health"]["endpoints"][0]
        assert (ep["host"], ep["port"]) == ("172.17.0.1", 8094)
        assert ep["rules"] == [{"allow": {"method": "GET", "path": "/guard/health"}}]

    POLICY_VOICE = """
version: 1
network_policies:
  lm_studio:
    endpoints:
      - {host: 10.0.0.5, port: 1234, allowed_ips: [10.0.0.5/32]}
  voice:
    endpoints:
      - host: 192.0.2.1
        port: 8093
        protocol: rest
        allowed_ips: [192.0.2.1/32]
        rules:
          - allow: {method: POST, path: /v1/audio/transcriptions}
"""

    def test_voice_token_config_and_policy(self, repo):
        path = repo / "infra/agent-image/policy.yaml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.POLICY_VOICE)
        r = rt(repo)
        plain = r.load("alpha")
        # no voice: no token, speech-to-text off, and the rule is removed
        assert "LOGOS_VOICE_TOKEN" not in r.env_file(plain, "logos-home-alpha")
        assert yaml.safe_load(r.config_text("alpha", plain, voice_token="tok"))["stt"] == {"enabled": False}
        assert "voice" not in yaml.safe_load(r.policy_path("alpha", plain).read_text())["network_policies"]
        on = {**plain, "voice": True}
        assert "LOGOS_VOICE_TOKEN=" in r.env_file(on, "logos-home-alpha")
        assert yaml.safe_load(r.config_text("alpha", on, voice_token="tok"))["stt"] == {
            "enabled": True, "provider": "openai", "echo_transcripts": False,      # no "I heard: ..." message
            "openai": {"api_key": "tok", "base_url": "http://172.17.0.1:8093/v1", "model": "whisper-1"}}
        echo = {**on, "voice_echo": True}                                    # the person sees what was heard
        assert yaml.safe_load(r.config_text("alpha", echo, voice_token="tok"))["stt"]["echo_transcripts"] is True
        ep = yaml.safe_load(r.policy_path("alpha", on).read_text())["network_policies"]["voice"]["endpoints"][0]
        assert (ep["host"], ep["port"], ep["allowed_ips"]) == ("172.17.0.1", 8093, ["172.17.0.1/32"])
        assert ep["rules"] == [{"allow": {"method": "POST", "path": "/v1/audio/transcriptions"}}]

    def test_get_never_creates_a_missing_volume(self, repo):
        runner = FakeRunner()
        assert rt(repo, runner).get("logos-home-nobody", ".env") == ""
        assert runner.matching("docker", "run") == []

    def test_noticeboard_job_and_soul(self, repo, capsys):
        runner = FakeRunner()
        r = rt(repo, runner)
        agent = {**r.load("alpha"), "noticeboard": True}
        assert "## The household noticeboard" in r.soul_text(agent)
        assert "household noticeboard" not in r.soul_text(r.load("alpha"))
        assert "# Voice notes" in r.soul_text({**r.load("alpha"), "voice": True})
        assert "# Voice notes" not in r.soul_text(r.load("alpha"))
        assert "LOGOS_NOTICEBOARD_URL=http://172.17.0.1:8090/mcp" in r.env_file(agent, "logos-home-alpha")
        r.ensure_jobs("alpha", {**agent, "matrix": {"enabled": True}}, "logos-home-alpha")
        created = [c[-1] for c in runner.matching("openshell", "sandbox", "exec") if "cron create" in c[-1]]
        (job,) = [c for c in created if "noticeboard-check" in c]
        assert "--monitor-script noticeboard_state.py" in job and "--deliver matrix" in job
        assert "--script noticeboard_peek.py" in job and "--failure-deliver local" in job   # 7 Dec: given its messages
        assert '"3,13,23,33,43,53 * * * *"' in job
        (digest,) = [c for c in created if "weekly-digest" in c]
        assert '"20 18 * * 0"' in digest and "--deliver matrix" in digest
        (urgent,) = [c for c in created if "noticeboard-urgent" in c]
        assert "--no-agent --script noticeboard_urgent.py" in urgent and "--deliver matrix" in urgent
        assert "LOGOS_NOTICEBOARD_POLL_URL=http://172.17.0.1:8092" in r.env_file(agent, "logos-home-alpha")

    def test_up_records_every_job_it_installs_as_logos_own_and_drops_the_ones_the_agent_no_longer_has(self, repo):
        """The gateway's record of an agent's jobs (gateway/job_records.py) is what `up` installed, written at the one place
        a job is created and tidied at the end of `up`."""
        from gateway import job_records as jr
        runner = FakeRunner()
        r = rt(repo, runner)
        agent = {**r.load("alpha"), "matrix": {"enabled": True}, "noticeboard": True, "calendar": {"enabled": True, "person": "sam"},
                 "mail": {"enabled": True, "person": "sam", "calendar": True}}
        records = jr.JobRecords(repo / ".logos")
        records.set_own("alpha", "thread-summaries-gone", "old", "* * * * *", "UTC")
        records.set_own("alpha", "changes-logos", "retired job", "* * * * *", "UTC")
        records.note_agent_job("alpha", "abc123def456", "call mum", "Remind me.", "0 18 * * *", "UTC")
        made = []
        orig = r.job_ids
        r.job_ids = lambda name: {**orig(name), **{j: "0" * 12 for j in made}}
        sbx = r.sbx

        def watch(name, script, input=None):
            out = sbx(name, script, input)
            m = re.search(r"cron create --name (\S+)", script)
            if m:
                made.append(m.group(1))
            return out
        r.sbx = watch
        r.ensure_jobs("alpha", agent, "logos-home-alpha")
        assert made and set(made) <= set(art.MANAGED_JOBS)
        fresh = jr.JobRecords(repo / ".logos")
        for cmd, prompt in [(c[-1], i) for c, i in zip(runner.calls, runner.inputs) if "cron create" in c[-1]]:
            job = jr.parse_create(cmd, prompt)
            rec = fresh.own("alpha", job["name"])
            assert rec["fingerprint"] == jr.fingerprint(job["prompt"], job["script"], job["monitor_script"]), job["name"]
            assert rec["schedule"] == job["schedule"] and rec["made_by"] == "logos" and job["schedule"].count(" ") == 4
        assert fresh.own("alpha", "consolidate")["fingerprint"] == jr.fingerprint(
            next(i for c, i in zip(runner.calls, runner.inputs) if "--name consolidate " in c[-1]), "", "brain_inbox_state.sh")
        assert fresh.own("alpha", "thread-summaries-gone") is None and fresh.own("alpha", "changes-logos") is None
        assert fresh.agent_job("alpha", "abc123def456")["made_by"] == "agent"                       # not Logos's to tidy

    def test_plan_kinds_job_for_a_person_and_the_household_never_without_a_calendar(self, repo):
        """2 Dec: an event saved without what kind of plan gets one from its agent, quietly."""
        for agent, want in (({"calendar": {"enabled": True, "person": "sam"}}, True),
                            ({"role": "household", "calendar": {"enabled": True}}, True),
                            ({"calendar": {"enabled": False, "person": "sam"}}, False)):
            runner = FakeRunner()
            r = rt(repo, runner)
            r.ensure_jobs("alpha", {**r.load("alpha"), **agent}, "logos-home-alpha")
            jobs = [(c[-1], i) for c, i in zip(runner.calls, runner.inputs) if "--name plan-kinds " in c[-1]]
            assert bool(jobs) == want
            if want:
                ((job, prompt),) = jobs
                assert "--monitor-script plan_kinds_state.py" in job and "--deliver local" in job and '"5,20,35,50 * * * *"' in job
                assert prompt.startswith(art.LOGOS_JOB_MARK)

    def test_mail_calendar_job_for_a_second_person_and_the_household_check_prompt(self, repo):
        """C6 for someone else than the first person (30 Nov): `mail: {calendar: true}` with their own mail and calendar
        is all it takes; the job and its prompt name no one. The household agent's check carries its answers mark."""
        runner = FakeRunner()
        r = rt(repo, runner)
        agent = {**r.load("alpha"), "matrix": {"enabled": True}, "noticeboard": True,
                 "calendar": {"enabled": True, "person": "sam"},
                 "mail": {"enabled": True, "person": "sam", "calendar": True}}
        r.ensure_jobs("alpha", agent, "logos-home-alpha")
        cmds = [(c[-1], i) for c, i in zip(runner.calls, runner.inputs) if "cron create" in c[-1]]
        ((job, prompt),) = [(c, i) for c, i in cmds if "--name mail-calendar " in c]
        assert "--monitor-script mail_calendar_state.py" in job and "--deliver matrix" in job and '"5,20,35,50 * * * *"' in job
        assert prompt.startswith(art.LOGOS_JOB_MARK) and art.LOGOS_ANSWERS_MARK not in prompt
        ((_c, check),) = [(c, i) for c, i in cmds if "--name noticeboard-check " in c]
        assert art.LOGOS_ANSWERS_MARK not in check                        # a person's agent: no exception

        runner = FakeRunner()
        r = rt(repo, runner)
        r.member_agents = lambda name, a: ["alex", "sam"]
        house = {**r.load("alpha"), "matrix": {"enabled": True}, "noticeboard": True, "role": "household"}
        r.ensure_jobs("alpha", house, "logos-home-alpha")
        cmds = [(c[-1], i) for c, i in zip(runner.calls, runner.inputs) if "cron create" in c[-1]]
        ((_c, check),) = [(c, i) for c, i in cmds if "--name noticeboard-check " in c]
        assert art.LOGOS_ANSWERS_MARK in check and "`alex`, `sam`" in check
        assert not [c for c, _ in cmds if "--name mail-calendar " in c]

    def test_no_weekly_digest_without_matrix_or_when_disabled(self, repo):
        for agent_extra in ({}, {"matrix": {"enabled": True}, "digest": {"enabled": False}}):
            runner = FakeRunner()
            r = rt(repo, runner)
            r.ensure_jobs("alpha", {**r.load("alpha"), **agent_extra}, "logos-home-alpha")
            assert not [c for c in runner.matching("openshell", "sandbox", "exec") if "weekly-digest" in c[-1]]

    def test_morning_briefing_jobs(self, repo):
        runner = FakeRunner()
        r = rt(repo, runner)
        agent = {**r.load("alpha"), "matrix": {"enabled": True}, "calendar": {"enabled": True, "person": "gary"}}
        r.ensure_jobs("alpha", agent, "logos-home-alpha")
        created = [c[-1] for c in runner.matching("openshell", "sandbox", "exec") if "cron create" in c[-1]]
        (weekday,) = [c for c in created if "--name morning-briefing " in c]
        (weekend,) = [c for c in created if "--name morning-briefing-weekend " in c]
        assert '"0 7 * * 1-5"' in weekday and '"0 9 * * 0,6"' in weekend
        for job in (weekday, weekend):
            assert "--script briefing_today.py" in job and "--no-agent" not in job
            assert "--catch-up off" in job and "--deliver matrix" in job and "--failure-deliver local" in job
        (check,) = [c for c in created if "--name morning-briefing-check " in c]
        (wcheck,) = [c for c in created if "--name morning-briefing-weekend-check " in c]
        assert '"15 7 * * 1-5"' in check and '"15 9 * * 0,6"' in wcheck
        for job in (check, wcheck):
            assert "--no-agent --script briefing_check.py" in job and "--deliver matrix" in job
        assert art.minutes_later("50 23 * * *") is None and art.minutes_later("*/5 7 * * *") is None
        assert art.minutes_later("55 6 * * 1-5") == "10 7 * * 1-5"
        own = {**agent, "briefing": {"weekdays": "30 6 * * 1-5"}}
        assert art.briefing(own) == {"weekdays": "30 6 * * 1-5", "weekends": "0 9 * * 0,6", "speaker": False}

    def test_daily_changes_jobs(self, repo):
        runner = FakeRunner()
        r = rt(repo, runner)
        agent = {**r.load("alpha"), "role": "household", "matrix": {"enabled": True}, "changes": {"enabled": True}}
        r.ensure_jobs("alpha", agent, "logos-home-alpha")
        cmds = [c[-1] for c in runner.matching("openshell", "sandbox", "exec")]
        created = [c for c in cmds if "cron create" in c]
        want = {"changes-daily": ("changes_daily.py", '"0 16 * * *"'),
                "changes-week": ("changes_week.py", '"10 16 * * 0"')}
        for job, (script, when) in want.items():
            (c,) = [c for c in created if f"--name {job} " in c]
            assert f"--script {script}" in c and when in c and "--no-agent" not in c
            assert "--catch-up off" in c and "--deliver matrix" in c and "--failure-deliver local" in c
        (check,) = [c for c in created if "--name changes-check " in c]
        assert "--no-agent --script changes_check.py" in check and '"20 16 * * *"' in check
        assert set(want) | {"changes-check"} <= set(art.MANAGED_JOBS)
        # The four retired jobs are still managed, so `up` removes them from existing sandboxes.
        assert {"changes-homelab", "changes-logos", "changes-homelab-week", "changes-logos-week"} <= set(art.MANAGED_JOBS)
        assert not [c for c in created if "changes-homelab" in c or "changes-logos" in c]
        assert art.changes_jobs({**agent, "matrix": {}}) == []             # nowhere to post: no jobs
        assert art.changes_jobs({**agent, "changes": {}}) == []
        assert [j for j, _, _ in art.changes_jobs({**agent, "changes": {"enabled": True, "weekly": False}})] == [
            "changes-daily", "changes-check"]

    def test_monitor_state_is_carried_across_job_recreation(self, repo):
        runner = FakeRunner()
        r = rt(repo, runner)
        r.ensure_jobs("alpha", {**r.load("alpha"), "noticeboard": True}, "logos-home-alpha")
        cmds = [c[-1] for c in runner.matching("openshell", "sandbox", "exec")]
        save = next(i for i, c in enumerate(cmds) if "carry_monitor_state.py save" in c)
        restore = next(i for i, c in enumerate(cmds) if "carry_monitor_state.py restore" in c)
        created = [i for i, c in enumerate(cmds) if "cron create" in c]
        assert save < min(created) and restore > max(created)
        origin = next(i for i, c in enumerate(cmds) if "carry_monitor_state.py origin" in c)
        assert origin > restore                    # jobs that speak in the person's chat get it as their origin
        assert "/opt/hermes/.venv/bin/python" in cmds[save]

    def test_outage_jobs(self, repo):
        for extra, rerun, watch in (({}, False, False),
                                    ({"model": {"gateway": True}}, True, False),
                                    ({"model": {"gateway": True}, "role": "household", "matrix": {"enabled": True}}, True, True),
                                    ({"model": {"gateway": True}, "role": "household"}, True, False)):
            runner = FakeRunner()
            r = rt(repo, runner)
            agent = {**r.load("alpha"), **extra}
            agent["model"] = {**r.load("alpha")["model"], **extra.get("model", {})}
            r.ensure_jobs("alpha", agent, "logos-home-alpha")
            created = [c[-1] for c in runner.matching("openshell", "sandbox", "exec") if "cron create" in c[-1]]
            reruns = [c for c in created if "--name rerun-after-outage " in c]
            watches = [c for c in created if "--name model-watch " in c]
            assert bool(reruns) == rerun and bool(watches) == watch, extra
            if reruns:
                assert "--no-agent --script rerun_after_outage.py" in reruns[0] and "--deliver local" in reruns[0]
            if watches:
                assert '"* * * * *"' in watches[0] and "--deliver matrix" in watches[0]

    def test_no_briefing_for_household_without_matrix_or_person_or_when_off(self, repo):
        person = {"calendar": {"enabled": True, "person": "gary"}, "matrix": {"enabled": True}}
        for extra in ({**person, "role": "household"}, {"calendar": person["calendar"]},
                      {"matrix": {"enabled": True}}, {**person, "briefing": {"enabled": False}}):
            runner = FakeRunner()
            r = rt(repo, runner)
            r.ensure_jobs("alpha", {**r.load("alpha"), **extra}, "logos-home-alpha")
            assert not [c for c in runner.matching("openshell", "sandbox", "exec") if "morning-briefing" in c[-1]]

    def test_no_providers_means_no_provider_flags(self, repo):
        r = rt(repo)
        agent = {**r.load("alpha"), "providers": []}
        assert "--provider" not in r.create_argv("alpha", agent)

    def test_config_text(self, repo):
        r = rt(repo)
        text = r.config_text("alpha", r.load("alpha"))
        assert text.startswith("# Written by scripts/logos-agent; edit agents/alpha.yaml instead.\n")
        assert art.yaml.safe_load(text) == {
            "_config_version": 53, "timezone": "Europe/London",
            "model": {"default": "some/model", "provider": "lmstudio",
                      "base_url": "http://10.0.0.5:1234/v1", "context_length": 65536},
            "agent": {"auto_recovery_cycles": 0, "disabled_toolsets": ["web", "browser", "delegation"], "max_turns": 40,
                      "gateway_notify_interval": 0},
            "tools": {"tool_search": {"enabled": "off"}},
            "compression": {"threshold": 0.8},                                 # chats are summarised late
            "context_file_max_chars": 100000,                                  # SOUL.md is never cut
            "cron": {"wrap_response": False, "mirror_delivery": True},         # no header; agent sees its own jobs
            "updates": {"check": False}, "model_catalog": {"enabled": False},   # no calling home
            "models_dev": {"url": "http://172.17.0.1:8091/api/v2/models-dev/api.json"},  # Logos's copy of the catalogue
            "memory": {"memory_char_limit": 12000},
            "plugins": {"enabled": ["logos-waitlist", "logos-voice", "logos-verified-only", "logos-matrix-flat", "logos-turn-time", "logos-reactions", "logos-job-limits", "logos-media-batch", "logos-alert-text", "logos-vault", "logos-voice-tag", "logos-speaker-chat", "logos-speaker-say", "logos-rename", "logos-household-words", "logos-prefs", "logos-homelab", "logos-skills-library", "logos-fast-home", "logos-steer-guard", "logos-reply-mention", "logos-job-where", "logos-thread-memory", "logos-origin", "logos-group-follow", "logos-data-fence"]},
            "stt": {"enabled": False}}

    def test_config_text_session_reset_is_set_and_called_through_thread_memory(self, repo):
        r = rt(repo)
        agent = r.load("alpha")
        agent["session_reset"] = {"mode": "daily", "at_hour": 3}
        cfg = art.yaml.safe_load(r.config_text("alpha", agent))
        assert cfg["plugins"] == {"enabled": ["logos-waitlist", "logos-voice", "logos-verified-only", "logos-matrix-flat", "logos-turn-time", "logos-reactions", "logos-job-limits", "logos-media-batch", "logos-alert-text", "logos-vault", "logos-voice-tag", "logos-speaker-chat", "logos-speaker-say", "logos-rename", "logos-household-words", "logos-prefs", "logos-homelab", "logos-skills-library", "logos-fast-home", "logos-steer-guard", "logos-reply-mention", "logos-job-where", "logos-thread-memory", "logos-origin", "logos-group-follow", "logos-data-fence"]}
        assert cfg["session_reset"] == {"mode": "daily", "at_hour": 3}
        agent["session_reset"] = {"mode": "none"}
        assert art.yaml.safe_load(r.config_text("alpha", agent))["plugins"] == {"enabled": ["logos-waitlist", "logos-voice", "logos-verified-only", "logos-matrix-flat", "logos-turn-time", "logos-reactions", "logos-job-limits", "logos-media-batch", "logos-alert-text", "logos-vault", "logos-voice-tag", "logos-speaker-chat", "logos-speaker-say", "logos-rename", "logos-household-words", "logos-prefs", "logos-homelab", "logos-skills-library", "logos-fast-home", "logos-steer-guard", "logos-reply-mention", "logos-job-where", "logos-thread-memory", "logos-origin", "logos-group-follow", "logos-data-fence"]}

    def test_config_text_without_brain_index_keeps_default_memory_limit(self, repo):
        r = rt(repo)
        agent = r.load("alpha")
        agent["brain_index"] = False
        assert "memory" not in art.yaml.safe_load(r.config_text("alpha", agent))

    def test_soul_is_persona_plus_shared_rules(self, repo):
        r = rt(repo)
        assert r.soul_text(r.load("alpha")) == "You are Alpha.\n\nShared brain rules.\n\nJudgement rules.\n"

    def test_up_runs_the_whole_sequence(self, repo, capsys):
        runner = FakeRunner()
        r = rt(repo, runner)
        assert r.up("alpha") == 0
        assert runner.volumes == {"logos-home-alpha", "logos-brain-alpha"}
        (create,) = runner.matching("openshell", "sandbox", "create")
        assert create == r.create_argv("alpha", r.load("alpha"))
        # nothing existed, so nothing was deleted first
        assert runner.matching("openshell", "sandbox", "delete") == []
        # config, Logos' plugins, soul and env were written to the home volume before the sandbox was created
        written = [c[-1] for c in runner.calls[:runner.calls.index(create)]
                   if c[:2] == ["docker", "run"] and "cat > /v/" in c[-1]]
        assert [w.split("cat > /v/")[1].split(" ")[0] for w in written] == [
            ".env", "config.yaml", "plugins/logos_note.py", "logos-agents.json", "plugins/logos_parked.py", "outage_rules.json", "plugins/logos-waitlist/__init__.py", "plugins/logos-waitlist/plugin.yaml",
            "plugins/logos-voice/__init__.py", "plugins/logos-voice/plugin.yaml",
            "plugins/logos-verified-only/__init__.py", "plugins/logos-verified-only/plugin.yaml",
            "plugins/logos-matrix-flat/__init__.py", "plugins/logos-matrix-flat/plugin.yaml",
            "plugins/logos-turn-time/__init__.py", "plugins/logos-turn-time/plugin.yaml",
            "plugins/logos-reactions/__init__.py", "plugins/logos-reactions/plugin.yaml",
            "plugins/logos-job-limits/__init__.py", "plugins/logos-job-limits/plugin.yaml",
            "plugins/logos-media-batch/__init__.py", "plugins/logos-media-batch/plugin.yaml",
            "plugins/logos-alert-text/__init__.py", "plugins/logos-alert-text/plugin.yaml",
            "plugins/logos-vault/__init__.py", "plugins/logos-vault/plugin.yaml",
            "plugins/logos-voice-tag/__init__.py", "plugins/logos-voice-tag/plugin.yaml",
            "plugins/logos-speaker-chat/__init__.py", "plugins/logos-speaker-chat/plugin.yaml",
            "plugins/logos-speaker-say/__init__.py", "plugins/logos-speaker-say/plugin.yaml",
            "plugins/logos-rename/__init__.py", "plugins/logos-rename/plugin.yaml",
            "plugins/logos-household-words/__init__.py", "plugins/logos-household-words/plugin.yaml", "plugins/logos-prefs/__init__.py", "plugins/logos-prefs/plugin.yaml", "plugins/logos-homelab/__init__.py", "plugins/logos-homelab/plugin.yaml", "plugins/logos-skills-library/__init__.py", "plugins/logos-skills-library/plugin.yaml", "plugins/logos-fast-home/__init__.py", "plugins/logos-fast-home/plugin.yaml", "plugins/logos-steer-guard/__init__.py", "plugins/logos-steer-guard/plugin.yaml", "plugins/logos-reply-mention/__init__.py", "plugins/logos-reply-mention/plugin.yaml", "plugins/logos-job-where/__init__.py", "plugins/logos-job-where/plugin.yaml", "plugins/logos-thread-memory/__init__.py", "plugins/logos-thread-memory/plugin.yaml",
            "plugins/logos-web-confirm/__init__.py", "plugins/logos-web-confirm/plugin.yaml", "plugins/logos-panel/__init__.py", "plugins/logos-panel/plugin.yaml", "plugins/logos-buy-cards/__init__.py", "plugins/logos-buy-cards/plugin.yaml", "plugins/logos-origin/__init__.py", "plugins/logos-origin/plugin.yaml", "plugins/logos-group-follow/__init__.py", "plugins/logos-group-follow/plugin.yaml", "plugins/logos-data-fence/__init__.py", "plugins/logos-data-fence/plugin.yaml", "SOUL.md"]
        out = capsys.readouterr().out
        assert "alpha: Ready" in out
        assert "jobs: brain-commit, consolidate" in out

    def test_up_starts_the_web_reader_for_a_changes_only_agent(self, repo, monkeypatch):
        # DC1: the household agent has no web search but needs the reader for /changes, and the
        # reader must start after the agent's .env (with its changes token) is written.
        web_host = art._sibling("web_host")          # the copy the runtime itself uses
        runner = FakeRunner()
        r = rt(repo, runner)
        started = []
        monkeypatch.setattr(web_host.WebHost, "up", lambda self: started.append(len(runner.calls)) or False)
        (repo / "agents" / "alpha.yaml").write_text((repo / "agents" / "alpha.yaml").read_text()
                                                    + "changes:\n  enabled: true\n")
        assert r.up("alpha") == 0
        env_written = next(i for i, c in enumerate(runner.calls) if c[:2] == ["docker", "run"] and "cat > /v/.env" in c[-1])
        assert started and started[0] > env_written

    def test_up_without_home_assistant_warns_and_starts_without_the_house(self, repo, monkeypatch, capsys):
        # Home Assistant is optional: an agent that asks for the house starts without its tools (clean install, 12 Dec).
        house_host = art._sibling("house_host")
        monkeypatch.setattr(house_host.HouseHost, "up", lambda self: pytest.fail("house service started without HA"))
        (repo / "agents" / "alpha.yaml").write_text((repo / "agents" / "alpha.yaml").read_text()
                                                    + "house:\n  enabled: true\n  domains: [light, todo]\n")
        runner = FakeRunner()
        r = rt(repo, runner)
        assert r.up("alpha") == 0
        err = capsys.readouterr().err
        assert "Home Assistant is not set up" in err and "alpha starts without the lights and lists tools" in err
        (create,) = runner.matching("openshell", "sandbox", "create")
        assert create == r.create_argv("alpha", {**r.load("alpha"), "house": {"enabled": False}})
        env = next(c[-1] for c in runner.calls if c[:2] == ["docker", "run"] and "cat > /v/.env" in c[-1])
        assert "LOGOS_HOUSE_URL" not in env

    def test_up_warns_too_when_the_households_file_already_left_the_house_out(self, repo, monkeypatch, capsys):
        # 13 Dec: with a households file the loaded agent already had the house off without HA, so no warning came.
        (repo / "agents" / "alpha.yaml").write_text((repo / "agents" / "alpha.yaml").read_text()
                                                    + "house:\n  enabled: true\n")
        r = rt(repo, FakeRunner())
        load = r.load
        monkeypatch.setattr(r, "load", lambda n, settings=True: {**load(n, settings), "house": {"enabled": False}})
        assert r.up("alpha") == 0
        assert "alpha starts without the lights and lists tools" in capsys.readouterr().err

    def test_up_with_home_assistant_set_up_still_starts_the_house(self, repo, monkeypatch):
        house_host = art._sibling("house_host")
        started = []
        monkeypatch.setattr(house_host.HouseHost, "up", lambda self: started.append(True) or False)
        cfg = repo / ".test-config" / "logos"
        cfg.mkdir(parents=True)
        (cfg / "home-assistant").write_text("HA_URL=http://192.0.2.10\nHA_TOKEN=t\n")
        (repo / "souls" / "_shared" / "house.md").write_text("## The house\n")
        (repo / "agents" / "alpha.yaml").write_text((repo / "agents" / "alpha.yaml").read_text()
                                                    + "house:\n  enabled: true\n  domains: [light]\n")
        assert rt(repo).up("alpha") == 0
        assert started == [True]

    def test_up_replaces_an_existing_sandbox(self, repo):
        runner = FakeRunner("alpha  openshell  then  Ready\n", volumes=["logos-home-alpha", "logos-brain-alpha"])
        assert rt(repo, runner).up("alpha") == 0
        kinds = [c[2] for c in runner.calls if c[:2] == ["openshell", "sandbox"] and c[2] in ("delete", "create")]
        assert kinds == ["delete", "create"]
        assert runner.matching("docker", "volume", "create") == []

    def test_up_reports_error_phase(self, repo, capsys):
        runner = FakeRunner()
        runner.after_create = "Error"
        assert rt(repo, runner).up("alpha") == 1
        assert "alpha: Error" in capsys.readouterr().out
        # no jobs are installed into a sandbox that did not come up
        assert runner.matching("openshell", "sandbox", "exec") == []

    def test_up_gives_up_waiting_without_real_sleep(self, repo):
        runner = FakeRunner()
        runner.after_create = "Provisioning"
        assert rt(repo, runner).up("alpha") == 1
        assert runner.slept == 120

    def test_cron_jobs_installed(self, repo):
        runner = FakeRunner()
        r = rt(repo, runner)
        r.up("alpha")
        scripts = [c[-1] for c in runner.matching("openshell", "sandbox", "exec")]
        assert all(c[:7] == ["openshell", "sandbox", "exec", "--name", "alpha", "--no-tty", "--"]
                   for c in runner.matching("openshell", "sandbox", "exec"))
        # stale copies of our two jobs are removed, then both are created
        removed = [s for s in scripts if "cron remove" in s]
        assert [s.split()[-1] for s in removed] == ["0123456789ab", "ba9876543210"]
        (commit,) = [s for s in scripts if "--name brain-commit" in s]
        assert '--no-agent --script brain_commit.sh --timezone Europe/London --deliver local "0 * * * *"' in commit
        (idx,) = [s for s in scripts if "--name brain-index" in s]
        assert '--no-agent --script brain_index.py --timezone Europe/London --deliver local "50 * * * *"' in idx
        assert any("python /opt/data/scripts/brain_index.py" in s for s in scripts)   # run once at `up`
        (con,) = [s for s in scripts if "--name consolidate" in s]
        assert '--workdir /opt/data/brain --timezone Europe/London --continuity --deliver local "0 3 * * *" "$(cat)"' in con
        from gateway.agent_runtime import LOGOS_JOB_MARK                   # Logos's own job: marked, may not send
        assert runner.inputs[runner.calls.index(next(c for c in runner.calls if c[-1] == con))] == f"{LOGOS_JOB_MARK}\n\nConsolidate the inbox.\n"

    def test_job_ids(self, repo):
        assert rt(repo).job_ids("alpha") == {"brain-commit": "0123456789ab", "consolidate": "ba9876543210"}


class TestDown:
    def test_deletes_and_waits(self, repo):
        runner = FakeRunner(LISTING)
        rt(repo, runner).down("gary")
        assert runner.matching("openshell", "sandbox", "delete") == [["openshell", "sandbox", "delete", "gary"]]
        assert "gary" not in art.parse_phases(runner.listing)
        assert runner.matching("docker") == []          # volumes are kept

    def test_missing_sandbox_is_a_no_op(self, repo):
        runner = FakeRunner(LISTING)
        rt(repo, runner).down("nobody")
        assert runner.matching("openshell", "sandbox", "delete") == []

    def test_delete_failure_raises(self, repo):
        runner = FakeRunner(LISTING)
        runner.fail[("openshell", "sandbox", "delete")] = Completed(1, "", "permission denied")
        with pytest.raises(AgentRuntimeError, match="permission denied"):
            rt(repo, runner).down("gary")


def test_exec_passes_command_through(repo):
    runner = FakeRunner()
    assert rt(repo, runner).exec("alpha", ["hermes", "--version"]) == 7
    assert runner.calls == [["openshell", "sandbox", "exec", "--name", "alpha", "--no-tty", "--", "hermes", "--version"]]


# ── OpenShellBackend ─────────────────────────────────────────────────────────

@pytest.fixture
def backend(repo):
    for n in ("gary", "bench", "bela", "broken", "ghost"):
        (repo / "agents" / f"{n}.yaml").write_text(AGENT_YAML.replace("alpha", n))
    return OpenShellBackend(rt(repo, FakeRunner(LISTING)))


class TestOpenShellBackend:
    def test_satisfies_protocol(self, backend):
        assert isinstance(backend, SandboxBackend)

    @pytest.mark.parametrize("phase,state", [
        ("Ready", "running"), ("Provisioning", "creating"), ("Stopped", "stopped"),
        ("Error", "error"), ("Missing", "missing"),
    ])
    def test_phase_mapping(self, phase, state):
        assert sb.state_for_phase(phase) == state

    def test_unknown_phase_is_error_with_detail(self, repo):
        b = OpenShellBackend(rt(repo, FakeRunner("alpha  ns  now  Hibernating\n")))
        st = b.status("alpha")
        assert st.state == "error" and "Hibernating" in st.detail

    @pytest.mark.parametrize("name,state", [
        ("gary", "running"), ("bench", "creating"), ("bela", "stopped"), ("broken", "error"),
    ])
    def test_status(self, backend, name, state):
        st = backend.status(name)
        assert (st.name, st.state) == (name, state)
        assert st.running == (state == "running")

    def test_status_of_missing_sandbox(self, backend):
        st = backend.status("ghost")
        assert st.state == "missing" and not st.running and st.url is None
        assert st.to_dict() == {"name": "ghost", "state": "missing", "detail": "Missing", "url": None}

    def test_status_never_raises(self, backend):
        backend.runtime.runner.run = lambda *a, **k: (_ for _ in ()).throw(FileNotFoundError("openshell"))
        st = backend.status("gary")
        assert st.state == "error" and "openshell" in st.detail
        assert backend.list() == []

    def test_list_is_defined_agents_that_have_a_sandbox(self, backend):
        got = {st.name: st.state for st in backend.list()}
        # "stray" has no definition, "ghost" and "alpha" have no sandbox, the header row is not an agent
        assert got == {"bench": "creating", "bela": "stopped", "broken": "error", "gary": "running"}
        assert len(backend.runtime.runner.matching("openshell", "sandbox", "list")) == 1

    def test_create_uses_the_named_definition(self, backend, capsys):
        st = backend.create({"id": "agent_1", "name": "ghost"})
        assert (st.name, st.state) == ("ghost", "running")
        (create,) = backend.runtime.runner.matching("openshell", "sandbox", "create")
        assert create[create.index("--name") + 1] == "ghost"

    def test_create_without_definition_is_an_error_status(self, backend):
        st = backend.create({"name": "undefined"})
        assert st.state == "error" and "no agent definition" in st.detail
        assert backend.runtime.runner.matching("openshell", "sandbox", "create") == []

    @pytest.mark.parametrize("bad", ["", "../etc", "Has Space", "a.local", "UPPER"])
    def test_unsafe_names_never_reach_a_command(self, backend, bad):
        assert backend.create({"name": bad}).state == "error"
        with pytest.raises(ValueError):
            backend.delete(bad)
        assert backend.runtime.runner.calls == []

    def test_start_is_a_no_op_when_running(self, backend):
        assert backend.start("gary").state == "running"
        assert backend.runtime.runner.matching("openshell", "sandbox", "create") == []

    def test_start_starts_a_stopped_sandbox_as_it_was(self, backend, capsys):
        assert backend.start("bela").state == "running"
        runner = backend.runtime.runner
        assert runner.matching("openshell", "sandbox", "start") == [["openshell", "sandbox", "start", "bela"]]
        assert runner.matching("openshell", "sandbox", "delete") == []
        assert runner.matching("openshell", "sandbox", "create") == []

    def test_start_recreates_an_agent_with_no_sandbox(self, backend, capsys):
        assert backend.start("ghost").state == "running"
        assert len(backend.runtime.runner.matching("openshell", "sandbox", "create")) == 1

    def test_stop_keeps_the_sandbox_and_the_volumes(self, backend, capsys):
        """F12 (30 Nov): stop no longer deletes the sandbox."""
        st = backend.stop("gary", by="gary")
        assert st.state == "stopped"
        runner = backend.runtime.runner
        assert runner.matching("openshell", "sandbox", "stop") == [["openshell", "sandbox", "stop", "gary"]]
        assert runner.matching("openshell", "sandbox", "delete") == []
        assert runner.matching("docker") == []
        assert backend.runtime.is_stopped("gary")

    def test_stop_of_an_agent_with_no_sandbox_is_an_error_status(self, backend):
        st = backend.stop("ghost")
        assert st.state == "error" and "no sandbox" in st.detail
        assert not backend.runtime.is_stopped("ghost")

    def test_delete(self, backend):
        assert backend.delete("gary") is None
        runner = backend.runtime.runner
        assert runner.matching("openshell", "sandbox", "delete") == [["openshell", "sandbox", "delete", "gary"]]
        assert runner.matching("docker") == []
        backend.delete("ghost")                       # already gone: nothing to do
        assert len(runner.matching("openshell", "sandbox", "delete")) == 1


class TestGetBackend:
    def test_default_is_null(self, monkeypatch):
        monkeypatch.delenv("LOGOS_SANDBOX_BACKEND", raising=False)
        assert isinstance(sb.get_backend(), NullBackend)

    @pytest.mark.parametrize("value", ["", "null", "docker", "none"])
    def test_other_values_stay_null(self, monkeypatch, value):
        monkeypatch.setenv("LOGOS_SANDBOX_BACKEND", value)
        assert isinstance(sb.get_backend(), NullBackend)

    def test_openshell_selected_by_env(self, monkeypatch):
        monkeypatch.setattr(sb, "_openshell_backend", None)
        monkeypatch.setenv("LOGOS_SANDBOX_BACKEND", "openshell")
        b = sb.get_backend()
        assert isinstance(b, OpenShellBackend)
        assert sb.get_backend() is b                  # one per process
        assert b.runtime.repo == REPO


# ── scripts/logos-agent stays a thin CLI over the module ─────────────────────

@pytest.fixture
def cli(repo, monkeypatch):
    path = REPO / "scripts" / "logos-agent"
    loader = SourceFileLoader("logos_agent_cli", str(path))
    spec = importlib.util.spec_from_loader("logos_agent_cli", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    runner = FakeRunner(LISTING)

    class Module:
        AgentRuntimeError = AgentRuntimeError

        @staticmethod
        def AgentRuntime(_repo):
            return AgentRuntime(repo, runner, env={"HOME": str(repo), "XDG_CONFIG_HOME": str(repo / ".test-config")})

    monkeypatch.setattr(mod, "_runtime_module", lambda: Module)
    mod.runner = runner
    return mod


class TestCli:
    def test_help(self, cli, capsys):
        assert cli.main(["logos-agent", "--help"]) == 0
        assert cli.main(["logos-agent"]) == 0
        assert "scripts/logos-agent up <name>" in capsys.readouterr().out
        assert cli.runner.calls == []

    def test_unknown_or_incomplete_command_is_usage_error(self, cli, capsys):
        assert cli.main(["logos-agent", "frobnicate"]) == 2
        assert cli.main(["logos-agent", "up"]) == 2
        assert cli.main(["logos-agent", "exec", "gary", "ls"]) == 2
        assert cli.runner.calls == []

    def test_status_all_and_one(self, cli, repo, capsys):
        (repo / "agents" / "gary.yaml").write_text("name: gary\n")
        (repo / "agents" / "gary.local.yaml").write_text("{}\n")
        assert cli.main(["logos-agent", "status"]) == 0
        assert capsys.readouterr().out == "alpha: Missing\ngary: Ready\n"
        assert cli.main(["logos-agent", "status", "bench"]) == 0
        assert capsys.readouterr().out == "bench: Provisioning\n"

    def test_down(self, cli, capsys):
        assert cli.main(["logos-agent", "down", "gary"]) == 0
        assert capsys.readouterr().out == "gary: deleted (volumes kept)\n"
        assert cli.runner.matching("openshell", "sandbox", "delete") == [["openshell", "sandbox", "delete", "gary"]]

    def test_up(self, cli, capsys):
        assert cli.main(["logos-agent", "up", "alpha"]) == 0
        assert "alpha: Ready" in capsys.readouterr().out

    def test_up_without_definition_exits_with_message(self, cli):
        with pytest.raises(SystemExit) as e:
            cli.main(["logos-agent", "up", "nope"])
        assert "no agent definition at" in str(e.value.code)

    def test_exec_returns_the_command_exit_code(self, cli):
        assert cli.main(["logos-agent", "exec", "gary", "--", "ls", "-la"]) == 7
        assert cli.runner.calls == [
            ["openshell", "sandbox", "exec", "--name", "gary", "--no-tty", "--", "ls", "-la"]]

    def test_real_module_loads_by_path(self):
        path = REPO / "scripts" / "logos-agent"
        loader = SourceFileLoader("logos_agent_cli2", str(path))
        mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("logos_agent_cli2", loader))
        loader.exec_module(mod)
        real = mod._runtime_module()
        assert real.AgentRuntime(REPO).repo == REPO
        assert hasattr(real, "SubprocessRunner")


def test_only_the_household_digest_speaks_of_the_household(tmp_path):
    from gateway.agent_runtime import digest_prompt
    (tmp_path / "weekly_digest.md").write_text((Path(__file__).resolve().parents[2] / "infra/agent-jobs/weekly_digest.md").read_text())
    private = digest_prompt(tmp_path, {"name": "bela"})
    house = digest_prompt(tmp_path, {"name": "household", "role": "household"})
    assert "household" not in private.lower() and "Do not send it" in private
    assert "The household's week" in house and "Do not send it" in house
    assert "Leave out anything about one person alone" in house
    from gateway.agent_runtime import LOGOS_JOB_MARK
    assert private.startswith(LOGOS_JOB_MARK) and house.startswith(LOGOS_JOB_MARK)


def test_the_household_answers_its_own_peoples_questions_back_to_their_agent(tmp_path):
    # 30 Nov: her question, sent through her agent, was answered in the group chat, and she was asked to
    # decide it. The household agent's check now answers a member's own agent's question on the noticeboard.
    from gateway.agent_runtime import noticeboard_check_prompt
    (tmp_path / "noticeboard_check.md").write_text((Path(__file__).resolve().parents[2] / "infra/agent-jobs/noticeboard_check.md").read_text())
    private = noticeboard_check_prompt(tmp_path, {"name": "bela"}, ["gary"])
    house = noticeboard_check_prompt(tmp_path, {"name": "household", "role": "household"}, ["bela", "gary"])
    assert "household agent" not in private and "must not call send_message" in private
    extra = house[len(private):]
    assert "`bela`, `gary`" in extra and 'kind "answer"' in extra and "[SILENT]" in extra
    assert "Do not pass it on to the group" in extra and "reminder or a shared change from them still" in extra
    assert noticeboard_check_prompt(tmp_path, {"name": "household", "role": "household"}, []) == private


def test_member_agents_are_those_of_one_household_person_alone(repo):
    from gateway.agent_runtime import AgentRuntime
    rt = AgentRuntime(repo)
    defs = {"household": {"role": "household", "owners": ["gary", "bela"]}, "gary": {"owners": ["gary"]},
            "bela": {"owners": ["bela"]}, "shared": {"owners": ["gary", "bela"]}, "sam": {"owners": ["sam"]}}
    rt.defined = lambda: sorted(defs)
    rt.load = lambda n, settings=True: defs[n]
    assert rt.member_agents("household", defs["household"]) == ["bela", "gary"]
    assert rt.member_agents("gary", defs["gary"]) == []


def test_a_routine_change_puts_back_only_the_routine_jobs(repo, monkeypatch):
    """Routines page (22 Nov): a new briefing time removes and re-creates the routine jobs only;
    brain saving, the noticeboard and the jobs people asked for are left alone."""
    listing = ("Scheduled jobs:\n"
               "  aaaaaaaaaaaa [active]\n    Name:      morning-briefing\n"
               "  bbbbbbbbbbbb [active]\n    Name:      weekly-digest\n"
               "  cccccccccccc [active]\n    Name:      brain-commit\n"
               "  dddddddddddd [active]\n    Name:      daily-question\n"
               "  eeeeeeeeeeee [active]\n    Name:      weekly-digest\n")          # twice, left by a fault (7 Dec)

    class Runner(FakeRunner):
        def run(self, argv, *, input=None, text=True):
            if list(argv)[:3] == ["openshell", "sandbox", "exec"] and "cron list" in argv[-1]:
                self.calls.append(list(argv)); self.inputs.append(input)
                return Completed(0, listing, "")
            return super().run(argv, input=input, text=text)
    runner = Runner(listing=LISTING)
    r = rt(repo, runner)
    monkeypatch.setattr(r, "load", lambda name: {"timezone": "Europe/London", "matrix": {"enabled": True},
                                                 "calendar": {"person": "gary"}, "model": {"provider": "lmstudio"},
                                                 "briefing": {"weekdays": "45 6 * * 1-5"}, "digest": {"schedule": "0 19 * * 5"}})
    r.refresh_routines("gary")
    scripts = [c[-1] for c in runner.calls if c[:3] == ["openshell", "sandbox", "exec"]]
    removed = [s.split()[-1] for s in scripts if "cron remove" in s]
    assert removed == ["aaaaaaaaaaaa", "bbbbbbbbbbbb", "eeeeeeeeeeee"]   # both copies; not brain-commit, daily-question
    created = [s for s in scripts if "cron create" in s]
    assert any("--name morning-briefing " in s and '"45 6 * * 1-5"' in s for s in created)
    assert any("--name weekly-digest " in s and '"0 19 * * 5"' in s for s in created)
    assert not any("brain-commit" in s or "noticeboard" in s for s in created)


def test_routine_jobs_are_put_back_one_at_a_time_per_agent(repo, monkeypatch):
    """7 Dec review: two quick changes put back side by side could leave a job twice. The second waits its turn."""
    import threading
    r = rt(repo, FakeRunner(LISTING))
    inside, most, gate = [0], [0], threading.Lock()

    def slow(name):
        with gate:
            inside[0] += 1; most[0] = max(most[0], inside[0])
        time.sleep(0.05)
        with gate:
            inside[0] -= 1
        return {}
    monkeypatch.setattr(r, "load", slow)
    for m in ("install_briefing", "install_digest", "install_changes"):
        monkeypatch.setattr(r, m, lambda *a: None)
    workers = [threading.Thread(target=r.refresh_routines, args=("gary",)) for _ in range(3)]
    [w.start() for w in workers]
    [w.join() for w in workers]
    assert most[0] == 1


def test_up_replaces_each_managed_job_just_before_making_it_again(repo, monkeypatch):
    """13 Dec (clean install): every managed job was removed first and the rest made over a minute or more, so a look
    in between (or an `up` stopped half-way: a gateway restart during People's restart of the household agent) found
    only some. Now a job's old copies go just before it is made again; one the agent no longer has goes at the end."""
    listing = ("Scheduled jobs:\n"
               "  aaaaaaaaaaaa [active]\n    Name:      brain-commit\n"
               "  bbbbbbbbbbbb [active]\n    Name:      consolidate\n"
               "  cccccccccccc [active]\n    Name:      consolidate\n"           # twice, left by a fault
               "  dddddddddddd [active]\n    Name:      changes-logos\n"         # retired: removed, never made
               "  eeeeeeeeeeee [active]\n    Name:      daily-question\n")       # someone's own: left alone

    class Runner(FakeRunner):
        def run(self, argv, *, input=None, text=True):
            if list(argv)[:3] == ["openshell", "sandbox", "exec"] and "cron list" in argv[-1]:
                self.calls.append(list(argv)); self.inputs.append(input)
                return Completed(0, listing, "")
            if list(argv)[:3] == ["openshell", "sandbox", "exec"] and "/health" in argv[-1]:
                return Completed(0, "200", "")
            return super().run(argv, input=input, text=text)
    runner = Runner(listing=LISTING)
    r = rt(repo, runner)
    r.ensure_jobs("gary", {"timezone": "UTC", "model": {"provider": "lmstudio"}}, "logos-home-gary")
    steps = [c[-1] for c in runner.calls if c[:3] == ["openshell", "sandbox", "exec"]
             and ("cron remove" in c[-1] or "cron create" in c[-1])]
    short = [("rm " + s.split()[-1]) if "cron remove" in s else ("mk " + s.split("--name ")[1].split()[0]) for s in steps]
    assert short[:2] == ["rm aaaaaaaaaaaa", "mk brain-commit"]
    i = short.index("mk consolidate")
    assert short[i - 2:i] == ["rm bbbbbbbbbbbb", "rm cccccccccccc"]
    assert short[-1] == "rm dddddddddddd" and "rm eeeeeeeeeeee" not in short
    assert short.count("rm aaaaaaaaaaaa") == 1
    assert r._replacing == {}                      # nothing left over for a later call


class TestStopStart:
    """F12 (30 Nov): stop an agent without deleting it; it stays stopped until started."""

    def test_stop_then_start_keeps_the_sandbox(self, repo, capsys):
        runner = FakeRunner(LISTING)
        r = rt(repo, runner)
        assert r.stop("gary", by="admin") == "Stopped" and r.is_stopped("gary")
        assert art.stopped_agents(r.env)["gary"]["by"] == "admin"
        assert r.start("gary") == 0 and not r.is_stopped("gary") and r.phase("gary") == "Ready"
        assert runner.matching("openshell", "sandbox", "delete") == []
        assert runner.matching("openshell", "sandbox", "create") == []

    def test_a_stopped_agent_is_never_recreated_by_up(self, repo, capsys):
        runner = FakeRunner(LISTING.replace("gary ", "alpha"), volumes=["logos-home-alpha", "logos-brain-alpha"])
        r = rt(repo, runner)
        r.stop("alpha")
        with pytest.raises(AgentRuntimeError, match="stopped on purpose"):
            r.up("alpha")
        assert runner.matching("openshell", "sandbox", "create") == []

    def test_start_recreates_when_the_sandbox_will_not_start(self, repo, capsys):
        runner = FakeRunner("NAME  CREATED  PHASE\nalpha  openshell  then  Stopped\n",
                            volumes=["logos-home-alpha", "logos-brain-alpha"])
        runner.after_start = "Error"
        r = rt(repo, runner)
        assert r.start("alpha") == 0
        assert "recreating it" in capsys.readouterr().out
        kinds = [c[2] for c in runner.calls if c[:2] == ["openshell", "sandbox"] and c[2] in ("start", "delete", "create")]
        assert kinds == ["start", "delete", "create"]

    def test_down_forgets_the_stop(self, repo, capsys):
        r = rt(repo, FakeRunner(LISTING))
        r.stop("gary")
        r.down("gary")
        assert not r.is_stopped("gary")

    def test_cli_stop_and_start(self, cli, capsys):
        assert cli.main(["logos-agent", "stop", "gary"]) == 0
        assert cli.runner.matching("openshell", "sandbox", "stop") == [["openshell", "sandbox", "stop", "gary"]]
        assert cli.main(["logos-agent", "status", "gary"]) == 0
        assert "gary: Stopped (stopped on purpose)" in capsys.readouterr().out
        assert cli.main(["logos-agent", "start", "gary"]) == 0
        assert cli.runner.matching("openshell", "sandbox", "start") == [["openshell", "sandbox", "start", "gary"]]


class TestRevive:
    """After a restart OpenShell leaves sandboxes in Error; revive recreates those only (23 Nov)."""

    def test_an_agent_in_error_is_recreated(self, repo, capsys):
        runner = FakeRunner("NAME  CREATED  PHASE\nalpha  openshell  then  \x1b[31mError\x1b[0m\n",
                            volumes=["logos-home-alpha", "logos-brain-alpha"])
        assert rt(repo, runner).revive() == ["alpha"]
        kinds = [c[2] for c in runner.calls if c[:2] == ["openshell", "sandbox"] and c[2] in ("delete", "create")]
        assert kinds == ["delete", "create"]

    def test_ready_and_stopped_agents_are_left_alone(self, repo):
        for listing in ("NAME  CREATED  PHASE\nalpha  openshell  then  Ready\n",      # running
                        "NAME  CREATED  PHASE\n"):                                    # taken down on purpose
            runner = FakeRunner(listing)
            assert rt(repo, runner).revive() == []
            assert runner.matching("openshell", "sandbox", "create") == []

    def test_an_agent_stopped_on_purpose_stays_stopped(self, repo, capsys):
        """F12: after a restart a stopped agent may come back in Error; it was stopped on purpose."""
        runner = FakeRunner("NAME  CREATED  PHASE\nalpha  openshell  then  \x1b[31mError\x1b[0m\n",
                            volumes=["logos-home-alpha", "logos-brain-alpha"])
        r = rt(repo, runner)
        art.set_stopped(r.env, "alpha", True, "gary")
        assert r.revive() == []
        assert runner.matching("openshell", "sandbox", "create") == []
        assert "stopped on purpose" in capsys.readouterr().out

    def test_waits_for_openshell_then_gives_up_without_touching_anything(self, repo, capsys):
        runner = FakeRunner("Error: could not connect to the gateway\n")
        assert rt(repo, runner).revive(wait_s=60) == []
        assert runner.slept == 60 and runner.matching("openshell", "sandbox", "create") == []
        assert "did not answer" in capsys.readouterr().out


def test_context_follows_the_model_servers_window_and_remembers_it(repo, tmp_path):
    runner = FakeRunner()
    runner.http_response = json.dumps({"data": [{"id": "some/model", "state": "loaded",
                                                 "loaded_context_length": 135168}]}).encode()
    r = rt(repo, runner, env={"HOME": str(tmp_path)})
    agent = r.load("alpha")
    assert r.context_for("alpha", agent) == 101376
    runner.http_response = b"not json"                 # the model PC is off: the last window seen
    assert r.context_for("alpha", agent) == 101376
    agent["model"]["context_auto"] = False
    assert r.context_for("alpha", agent) == int(agent["model"]["context_length"])


def test_context_with_one_slot_is_the_window_less_room_for_the_reply(repo, tmp_path):
    runner = FakeRunner()
    def answer(parallel):           # LM Studio's two lists in one answer (FakeRunner gives one for every address)
        return json.dumps({"data": [{"id": "some/model", "state": "loaded", "loaded_context_length": 135168}],
                           "models": [{"key": "some/model", "loaded_instances": [
                               {"id": "some/model", "config": {"context_length": 135168, "parallel": parallel}}]}]}).encode()
    runner.http_response = answer(3)
    r = rt(repo, runner, env={"HOME": str(tmp_path)})
    agent = r.load("alpha")
    assert r.context_for("alpha", agent) == 101376                    # 3 slots: 3/4 of the window
    runner.http_response = answer(1)
    assert r.context_for("alpha", agent) == 118784                    # 1 slot: the window less 16,384
    runner.http_response = b"not json"                                 # the PC is off: the last seen, slots too
    assert r.context_for("alpha", agent) == 118784
    runner.http_response = json.dumps({"data": [{"id": "some/model", "state": "loaded",
                                                 "loaded_context_length": 135168}]}).encode()
    assert r.context_for("alpha", agent) == 118784                    # window read, slots not: the last slots seen
    seen = json.loads(r.model_windows_file().read_text())
    assert seen["agent alpha"] == 118784 and any(k.endswith(" slots") and v == 1 for k, v in seen.items())


def test_context_with_no_window_ever_seen_keeps_the_definition(repo, tmp_path):
    r = rt(repo, FakeRunner(), env={"HOME": str(tmp_path)})
    agent = r.load("alpha")
    assert r.context_for("alpha", agent) == int(agent["model"]["context_length"])


def test_mail_calendar_is_switched_on_per_agent_and_its_check_wakes_the_model_only_for_new_mail(tmp_path):
    from gateway.agent_runtime import mail_calendar
    base = {"mail": {"enabled": True, "person": "gary"}, "calendar": {"enabled": True, "person": "gary"}}
    assert not mail_calendar(base)
    assert mail_calendar({**base, "mail": {**base["mail"], "calendar": True}})
    assert not mail_calendar({"mail": {"enabled": True, "person": "gary", "calendar": True}, "calendar": {"enabled": True}})
    import importlib.util
    spec = importlib.util.spec_from_file_location("mcs", Path(__file__).resolve().parents[2] / "infra/agent-jobs/mail_calendar_state.py")
    mcs = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mcs)
    t = 1796050000.0
    waiting = mcs.fingerprint({"waiting": 2, "newest": "b:9"}, t, "")
    assert waiting.startswith("waiting up to b:9, retry")
    assert mcs.fingerprint({"waiting": 2, "newest": "b:9"}, t + 60, waiting) == waiting          # same half hour: no rerun
    assert mcs.fingerprint({"waiting": 0}, t + 120, waiting) == waiting                         # handled: not a change
    assert mcs.fingerprint({"waiting": 1, "newest": "b:10"}, t + 180, waiting) != waiting       # new mail: run


def test_plan_kinds_monitor_runs_the_model_only_when_a_new_event_waits():
    spec = importlib.util.spec_from_file_location("pks", Path(__file__).resolve().parents[2] / "infra/agent-jobs/plan_kinds_state.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    assert m.fingerprint({"waiting": 0}, "2 waiting ab") == "nothing waiting"
    one = m.fingerprint({"waiting": 2, "fingerprint": "ab"}, "")
    assert one == m.fingerprint({"waiting": 2, "fingerprint": "ab"}, one)          # the same events: no new run
    assert one != m.fingerprint({"waiting": 2, "fingerprint": "cd"}, one)


def test_the_soul_limit_follows_the_agents_context():
    """One character for each token of context, never under the floor: a larger window allows more (7 Dec)."""
    from gateway.agent_runtime import SOUL_MAX_CHARS, soul_max_chars
    assert soul_max_chars(118_784) == 118_784
    assert soul_max_chars(262_144) == 262_144
    assert soul_max_chars(65_536) == SOUL_MAX_CHARS == 100_000
    assert soul_max_chars(0) == soul_max_chars(None) == soul_max_chars("x") == SOUL_MAX_CHARS


class TestProgress:
    """12 Dec fresh install: `up` was silent for minutes. A slow command is named, with the time, and its end."""

    def test_a_slow_command_is_named_and_its_end_said(self, capsys):
        p = art.Progress(on=True, first=0.05, every=10)
        with p.watch(art.step_label(["docker", "build", "-q", "-t", "logos-voice:1", "dir"])):
            time.sleep(0.3)
        out = capsys.readouterr().out
        assert "... building image logos-voice:1 (0s so far) [0s]" in out
        assert "building image logos-voice:1: done in 0s" in out

    def test_a_quick_command_and_the_gateway_stay_quiet(self, capsys):
        with art.Progress(on=True, first=5).watch("quick"):
            pass
        with art.Progress(on=False, first=0.01).watch("gateway"):
            time.sleep(0.1)
        art.Progress(on=False).say("nothing")
        assert capsys.readouterr().out == ""
        assert AgentRuntime.progress.on is False

    def test_labels(self):
        assert art.step_label(["docker", "pull", "img:2"]) == "pulling image img:2"
        assert art.step_label(["docker", "run", "-d", "--name", "logos-tts", "img"]) == "starting logos-tts"
        assert art.step_label(["openshell", "sandbox", "create", "--name", "x"]).startswith("creating the sandbox")
        assert art.step_label(["git", "status", "-s", "x"]) == "git status -s"
        assert art._secs(95) == "1m35s"
