"""13 Dec, third clean install: a context under hermes's 64,000 made every message fail with a pointer to "hermes logs".
`up` now stops before starting such an agent, and a failed reply says where the agent's own log is read."""
from pathlib import Path

import pytest

from gateway import agent_chat
from gateway import agent_runtime as art
from gateway.hermes_client import HermesEvent

REPO = Path(__file__).resolve().parents[2]


def test_a_context_under_hermes_minimum_is_refused_with_what_to_do():
    why = art.context_problem("household", 49_152)
    assert "49,152" in why and "64,000" in why and "81,920" in why and "docs/llama-swap.md" in why
    assert art.context_problem("household", 64_000) == ""
    assert art.context_problem("household", 118_784) == ""
    assert art.context_problem("household", None)              # unknown counts as too small


def test_up_stops_before_changing_anything(tmp_path, monkeypatch):
    calls = []
    rt = art.AgentRuntime.__new__(art.AgentRuntime)
    rt.env = {"LOGOS_HOME": str(tmp_path)}
    monkeypatch.setattr(rt, "is_stopped", lambda n: False)
    monkeypatch.setattr(rt, "_asks_house", lambda n: False, raising=False)
    monkeypatch.setattr(rt, "load", lambda n: {"name": n, "model": {"provider": "lmstudio", "context_length": 49_152}})
    monkeypatch.setattr(rt, "context_for", lambda n, a, ask=True: 49_152)
    monkeypatch.setattr(rt, "prove", lambda *a: calls.append("prove") or "ok")
    monkeypatch.setattr(rt, "ensure_volume", lambda v: calls.append(v))
    with pytest.raises(art.AgentRuntimeError, match="under the 64,000 hermes needs"):
        rt.up("household", load_model=False)
    assert calls == []


def test_a_failed_reply_points_to_the_agents_own_log():
    ev = HermesEvent(type="run_failed", name="run.failed",
                     error="Something went wrong. Check the gateway log (hermes logs) for details.")
    out = agent_chat.translate(ev, agent_chat.TurnState(agent="household"))
    assert "scripts/logos-agent logs household" in out[0]["content"]
    assert "hermes logs" not in out[0]["content"]
    plain = agent_chat.translate(HermesEvent(type="run_failed", name="run.failed", error="boom"),
                                 agent_chat.TurnState(agent="sam"))
    assert plain[0]["content"] == "boom Why: scripts/logos-agent logs sam on the Logos machine."


def test_logs_reads_the_home_volume():
    class Runner:
        def __init__(self):
            self.argv = []

        def run(self, argv, *, input=None, text=True):
            self.argv.append(argv)
            return type("P", (), {"returncode": 0, "stdout": "line\n", "stderr": ""})()
    r = Runner()
    rt = art.AgentRuntime(REPO, runner=r, env={})
    assert rt.logs("sam", 20) == "line\n"
    assert r.argv[-1][-4:] == ["tail", "-n", "20", "/v/logs/agent.log"]
    assert "logos-home-sam:/v:ro" in r.argv[-1]
    rt.logs("sam", errors=True)
    assert r.argv[-1][-1] == "/v/logs/errors.log"


def test_the_docs_ask_for_a_large_enough_window():
    doc = (REPO / "docs/llama-swap.md").read_text()
    assert "never under 64,000" in doc and "-c 81920" in doc
    readme = (REPO / "README.md").read_text()
    assert "at least 64k tokens** (65,536)" not in readme
    assert "scripts/logos-agent logs" in doc + readme
