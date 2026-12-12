"""F13 (30 Nov): every agent's rendered sandbox policy stays inside infra/agent-image/boundary.yaml.

The proofs use the real openshell-prover (it comes with OpenShell) and are skipped where it is not
installed, so CI still runs the rest. Nothing here touches Docker or a sandbox.
"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

from gateway import agent_runtime as art
from gateway.agent_runtime import AgentRuntime, AgentRuntimeError, Completed
from tests.unit.test_agent_runtime import AGENT_YAML, FakeRunner

REPO = Path(__file__).resolve().parents[2]
PROVER = shutil.which("openshell-prover")
needs_prover = pytest.mark.skipif(PROVER is None, reason="openshell-prover is not installed")


class ProverRunner(FakeRunner):
    """The fake for everything else; the real prover for the proof."""

    def run(self, argv, *, input=None, text=True):
        if argv[0] == "openshell-prover":
            p = subprocess.run(argv, capture_output=True, text=True, timeout=60)
            return Completed(p.returncode, p.stdout, p.stderr)
        return super().run(argv, input=input, text=text)


EXAMPLE = REPO / "agents" / "examples" / "person.yaml"   # a person's own agent, as `sam`


def _copy(tmp_path: Path, example: bool = False) -> Path:
    """The tracked agent definitions and policies, without this machine's untracked .local.yaml files.
    ``example``: with the example person's agent as agents/sam.yaml, as an install would have one."""
    repo = tmp_path / "repo"
    shutil.copytree(REPO / "agents", repo / "agents", ignore=shutil.ignore_patterns("*.local.yaml"))
    shutil.copytree(REPO / "infra" / "agent-image", repo / "infra" / "agent-image")
    if example:
        shutil.copy(EXAMPLE, repo / "agents" / "sam.yaml")
    return repo


def _rt(repo: Path, tmp_path: Path, runner=None) -> AgentRuntime:
    return AgentRuntime(repo, runner or ProverRunner(),
                        env={"HOME": str(tmp_path), "XDG_CONFIG_HOME": str(tmp_path / "config")})


def _sandboxed() -> list:
    names = sorted(p.stem for p in (REPO / "agents").glob("*.yaml") if not p.stem.endswith(".local"))
    return [n for n in names if (yaml.safe_load((REPO / "agents" / f"{n}.yaml").read_text()) or {}).get("sandbox") is not False]


@needs_prover
@pytest.mark.parametrize("name", _sandboxed() + ["sam"])
def test_every_agents_policy_is_within_the_boundary(name, tmp_path):
    repo = _copy(tmp_path, example=True)
    r = _rt(repo, tmp_path)
    assert r.prove(name, r.load(name)) == "within_boundary"


@needs_prover
def test_the_tracked_policy_with_every_rule_is_within_the_boundary(tmp_path):
    """The boundary holds every destination of policy.yaml, not only those today's agents use."""
    repo = _copy(tmp_path)
    (repo / "agents" / "alpha.yaml").write_text(AGENT_YAML)          # talks to the model server directly
    r = _rt(repo, tmp_path)
    agent = r.load("alpha")
    boundary = yaml.safe_load(r.boundary_path("alpha", agent).read_text())
    policy = yaml.safe_load((repo / "infra/agent-image/policy.yaml").read_text())
    for _, e in art._endpoints(policy["network_policies"]):         # the placeholders, filled as up fills them
        if e.get("host") == art.PLACEHOLDER_HOST:
            e["host"], e["allowed_ips"] = "172.17.0.1", ["172.17.0.1/32"]
        elif e.get("host") == "192.0.2.117":
            e["host"], e["allowed_ips"] = "10.0.0.5", ["10.0.0.5/32"]
    assert set(policy["network_policies"]) <= set(boundary["network_policies"])
    assert art.unmodelled_problems(policy["network_policies"], boundary["network_policies"]) == []
    out = tmp_path / "p.yaml"
    b = tmp_path / "b.yaml"
    out.write_text(yaml.safe_dump(art.as_l4(policy)))
    b.write_text(yaml.safe_dump(art.as_l4(boundary)))
    p = subprocess.run([PROVER, "check", "--boundary", str(b), str(out)], capture_output=True, text=True, timeout=60)
    assert "within_boundary" in p.stdout, p.stdout


@needs_prover
def test_a_site_outside_the_boundary_stops_up_before_anything_changes(tmp_path):
    repo = _copy(tmp_path)
    policy = yaml.safe_load((repo / "infra/agent-image/policy.yaml").read_text())
    policy["network_policies"]["somewhere"] = {
        "endpoints": [{"host": "example.com", "port": 443}],
        "binaries": [{"path": "/opt/hermes/tools/python-*/bin/python3*"}]}
    (repo / "infra/agent-image/policy.yaml").write_text(yaml.safe_dump(policy))
    runner = ProverRunner()
    r = _rt(repo, tmp_path, runner)
    with pytest.raises(AgentRuntimeError, match="exceeds_boundary"):
        r.up("dev", load_model=False)
    assert runner.matching("openshell", "sandbox") == []
    assert [c for c in runner.calls if c[0] == "docker" and c[1:3] != ["network", "inspect"]] == []   # only asked where the bridge is


# ── what the prover cannot model, checked by Logos ───────────────────────────────────────────

def _boundary() -> dict:
    return yaml.safe_load((REPO / "infra/agent-image/boundary.yaml").read_text())["network_policies"]


def _rule(**endpoint) -> dict:
    return {"r": {"endpoints": [{"host": art.PLACEHOLDER_HOST, **endpoint}]}}


def _mcp(port, tools, **extra) -> dict:
    return _rule(port=port, protocol="mcp", mcp={"versions": ["2025-06-18"]},
                 rules=[{"allow": {"method": "initialize"}},
                        {"allow": {"method": "tools/call", **({"tool": {"any": tools}} if tools else {})}}], **extra)


def test_mcp_within_the_boundary_passes():
    assert art.unmodelled_problems(_mcp(8099, ["mail_read"]), _boundary()) == []


@pytest.mark.parametrize("policy,why", [
    (_mcp(8099, ["mail_send"]), "mail_send"),                                    # a tool the boundary does not list
    (_mcp(8099, []), "any tool"),                                                # tools/call with no tool list
    (_rule(port=8099, protocol="rest", access="full"), "only be reached over mcp"),  # around the MCP inspection
    (_rule(port=8099), "only be reached over mcp"),                              # plain TCP to an MCP service
    (_mcp(8111, ["x"]), "does not have"),                                        # an MCP service it does not know
    (_rule(port=6167, protocol="rest", access="full", allow_encoded_slash=True), "access read-write"),
])
def test_more_than_the_boundary_is_caught(policy, why):
    problems = art.unmodelled_problems(policy, _boundary())
    assert problems and why in problems[0]


def test_as_l4_only_widens():
    got = art.as_l4({"network_policies": {**_mcp(8099, ["mail_read"]),
                                          "m": {"endpoints": [{"host": "h", "port": 6167, "protocol": "rest",
                                                               "access": "read-write", "allow_encoded_slash": True}]},
                                          "w": {"endpoints": [{"host": "h", "port": 8097, "protocol": "rest",
                                                               "rules": [{"allow": {"method": "GET", "path": "/weather"}}]}]}}})
    rules = got["network_policies"]
    assert rules["r"]["endpoints"][0] == {"host": art.PLACEHOLDER_HOST, "port": 8099}
    assert rules["m"]["endpoints"][0] == {"host": "h", "port": 6167}
    assert rules["w"]["endpoints"][0]["rules"]                       # the prover models plain REST as it is


# ── up() and the proof, with a stand-in prover ──────────────────────────────────────────────

def _alpha(tmp_path):
    repo = _copy(tmp_path)
    (repo / "agents" / "alpha.yaml").write_text(AGENT_YAML)
    return repo


@pytest.mark.parametrize("result", ["exceeds_boundary", "unsupported", "unknown"])
def test_anything_but_within_stops_up(tmp_path, result):
    runner = FakeRunner()
    runner.prover_result = result
    r = _rt(_alpha(tmp_path), tmp_path, runner)
    with pytest.raises(AgentRuntimeError, match=f"not proven within.*{result}"):
        r.up("alpha", load_model=False)
    assert runner.matching("openshell", "sandbox") == [] and len(runner.proved) == 1


def test_always_allowed_sites_are_left_out_of_the_proof(tmp_path, monkeypatch):
    """logos_net_* rules are checked by name by network_approvals; no fixed boundary can list them."""
    runner = FakeRunner()
    r = _rt(_alpha(tmp_path), tmp_path, runner)
    na = art._sibling("network_approvals")
    monkeypatch.setattr(na, "rules_for", lambda env, name: {"logos_net_docs_python_org_443": {
        "endpoints": [{"host": "docs.python.org", "port": 443}], "binaries": [{"path": "/usr/bin/curl"}]}})
    agent = r.load("alpha")
    assert "logos_net_docs_python_org_443" in Path(r.policy_path("alpha", agent)).read_text()
    assert r.prove("alpha", agent) == "within_boundary"
    proved = Path(runner.proved[0][-1]).read_text()
    assert "logos_net_" not in proved and "docs.python.org" not in proved


def test_a_missing_boundary_stops_up(tmp_path):
    repo = _alpha(tmp_path)
    (repo / art.BOUNDARY).unlink()
    runner = FakeRunner()
    with pytest.raises(AgentRuntimeError, match="no infra/agent-image/boundary.yaml"):
        _rt(repo, tmp_path, runner).up("alpha", load_model=False)
    assert runner.matching("openshell", "sandbox") == []


def test_every_calendar_tool_is_let_through_the_sandbox():
    # 30 Nov: add_birthday was added to the calendar service but not to the sandbox's list of calendar tools, so every
    # call failed in the sandbox with "Server returned an error response" and never reached the service.
    import ast
    repo = Path(__file__).resolve().parents[2]
    tree = ast.parse((repo / "gateway/calendar_service.py").read_text())
    tools = next(n.value for n in tree.body if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "TOOLS")
    names = {d.values[[k.value for k in d.keys].index("name")].value for d in tools.elts}
    for f in ("policy.yaml", "boundary.yaml"):
        doc = yaml.safe_load((repo / "infra/agent-image" / f).read_text())
        allowed = set()
        for e in doc["network_policies"]["calendar"]["endpoints"]:
            for r in e.get("rules") or []:
                allowed |= set(((r.get("allow") or {}).get("tool") or {}).get("any") or [])
        assert names <= allowed, f"{f} lacks {sorted(names - allowed)}"
