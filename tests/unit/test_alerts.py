"""gateway/alerts_service.py and gateway/alerts_host.py: the household agent's copy of the homelab's alerts."""
import importlib.util
import json
import sys
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]


def load(name, file):
    spec = importlib.util.spec_from_file_location(name, REPO / "gateway" / file)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


als = load("logos_alerts_service_test", "alerts_service.py")
alh = load("logos_alerts_host_test", "alerts_host.py")

NOW = 1_795_900_000.0       # 2026-11-28T…Z


class Clock:
    def __init__(self, t=NOW):
        self.t = t

    def __call__(self):
        return self.t


def webhook(status="firing", ends="0001-01-01T00:00:00Z", **extra):
    a = {"status": status, "labels": {"alertname": "AppConfigExportOverdue", "severity": "warning", "host_name": "docker"},
         "annotations": {"summary": "The nightly app config export has not succeeded for over 30 hours"},
         "startsAt": "2026-11-28T10:00:00.123456789Z", "endsAt": ends, "fingerprint": "abc123", **extra}
    return {"version": "4", "status": status, "receiver": "logos-household", "alerts": [a]}


def store(tmp_path, clock=None):
    return als.Store(str(tmp_path / "alerts.db"), clock=clock or Clock())


def test_firing_then_resolved_is_one_alert(tmp_path):
    s = store(tmp_path)
    assert s.add_alertmanager(webhook()) == 1
    r = s.recent(24)
    assert [a["alert"] for a in r["firing_now"]] == ["AppConfigExportOverdue"]
    assert r["firing_now"][0]["where"] == {"host_name": "docker"}
    assert r["firing_now"][0]["started"] == "2026-11-28T10:00:00Z"
    s.add_alertmanager(webhook("resolved", ends="2026-11-28T11:00:00Z"))
    r = s.recent(24)
    assert r["firing_now"] == []
    assert [(a["status"], a["ended"]) for a in r["resolved"]] == [("resolved", "2026-11-28T11:00:00Z")]


def test_a_new_firing_of_the_same_alert_is_kept_apart(tmp_path):
    s = store(tmp_path)
    s.add_alertmanager(webhook("resolved", ends="2026-11-28T11:00:00Z"))
    again = webhook()
    again["alerts"][0]["startsAt"] = "2026-11-28T20:00:00Z"
    s.add_alertmanager(again)
    r = s.recent(24)
    assert len(r["firing_now"]) == 1 and len(r["resolved"]) == 1


def test_notices_are_clipped_and_priority_bounded(tmp_path):
    s = store(tmp_path)
    s.add_notice({"source": "patcher", "title": "Patching needs attention (29 Nov)", "message": "x" * 5000, "priority": 9})
    (n,) = s.recent(24)["notices"]
    assert n["source"] == "patcher" and n["priority"] == 2 and len(n["message"]) == als.MAX_TEXT
    with pytest.raises(ValueError):
        s.add_notice({"source": "patcher"})
    with pytest.raises(ValueError):
        s.add_alertmanager({"status": "firing"})


def test_old_entries_are_dropped_after_30_days(tmp_path):
    clock = Clock()
    s = store(tmp_path, clock)
    s.add_notice({"title": "old"})
    clock.t += 31 * 24 * 3600
    s.add_notice({"title": "new"})
    assert [n["title"] for n in s.history(30)["notices"]] == ["new"]


def test_recent_only_looks_back_the_hours_asked(tmp_path):
    clock = Clock()
    s = store(tmp_path, clock)
    s.add_notice({"title": "two days ago"})
    clock.t += 48 * 3600
    assert s.recent(24)["notices"] == []
    assert [n["title"] for n in s.history(7)["notices"]] == ["two days ago"]


def test_go_nanosecond_times_parse():
    assert als.parse_time("2026-11-28T10:00:00.123456789Z") == pytest.approx(1795860000.123456)
    assert als.parse_time("0001-01-01T00:00:00Z") is None
    assert als.parse_time("not a time") is None


@pytest.fixture
def servers(tmp_path):
    svc = als.Service(store(tmp_path), {"household": {"token": "agent-tok"}}, "ingest-tok", log=lambda m: None)
    out = []
    for ingest in (True, False):
        srv = ThreadingHTTPServer(("127.0.0.1", 0), als.make_handler(svc, ingest=ingest))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        out.append(f"http://127.0.0.1:{srv.server_address[1]}")
    yield out
    # daemon threads end with the test process


def post(url, body, token=None):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json",
                                          **({"Authorization": f"Bearer {token}"} if token else {})})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"null")


def test_ingest_needs_its_own_token(servers):
    ingest, mcp = servers
    assert post(ingest + "/ingest/notice", {"title": "t"})[0] == 401
    assert post(ingest + "/ingest/notice", {"title": "t"}, "agent-tok")[0] == 401      # the agent's token only reads
    assert post(ingest + "/ingest/notice", {"title": "t"}, "ingest-tok") == (200, {"stored": 1})
    assert post(ingest + "/ingest/alertmanager", webhook(), "ingest-tok") == (200, {"stored": 1})
    assert post(ingest + "/ingest/notice", {}, "ingest-tok")[0] == 400
    # The MCP listener has no ingest path, and the ingest listener has no MCP.
    assert post(mcp + "/ingest/notice", {"title": "t"}, "ingest-tok")[0] == 404
    assert post(ingest + "/mcp", {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, "agent-tok")[0] == 404


def test_mcp_tools_read_what_was_posted(servers):
    ingest, mcp = servers
    post(ingest + "/ingest/alertmanager", webhook(), "ingest-tok")
    post(ingest + "/ingest/notice", {"source": "patcher", "title": "Patching done"}, "ingest-tok")
    assert post(mcp + "/mcp", {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, "ingest-tok")[0] == 401
    status, ans = post(mcp + "/mcp", {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, "agent-tok")
    assert status == 200 and [t["name"] for t in ans["result"]["tools"]] == ["recent_alerts", "alert_history"]
    status, ans = post(mcp + "/mcp", {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                                      "params": {"name": "recent_alerts", "arguments": {}}}, "agent-tok")
    got = json.loads(ans["result"]["content"][0]["text"])
    assert [a["alert"] for a in got["firing_now"]] == ["AppConfigExportOverdue"]
    assert [n["title"] for n in got["notices"]] == ["Patching done"]
    status, ans = post(mcp + "/mcp", {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                                      "params": {"name": "add_alert", "arguments": {}}}, "agent-tok")
    assert ans["error"]["code"] == -32602


# ── the host side ──

def test_only_the_household_agent_can_have_it():
    assert alh.uses_alerts({"role": "household", "homelab_alerts": {"enabled": True}})
    assert not alh.uses_alerts({"homelab_alerts": {"enabled": True}})             # a person's agent: never
    assert not alh.uses_alerts({"role": "household"})


def test_ingest_token_is_made_once_and_private(tmp_path, capsys):
    env = {"XDG_CONFIG_HOME": str(tmp_path)}
    tok = alh.ingest_token(env)
    path = tmp_path / "logos" / alh.INGEST_TOKEN_FILE
    assert path.stat().st_mode & 0o777 == 0o600 and alh.ingest_token(env) == tok
    assert str(path) in capsys.readouterr().out
    path.chmod(0o644)
    with pytest.raises(alh.AlertsError, match="chmod 600"):
        alh.ingest_token(env)


class Done:
    def __init__(self, rc=0):
        self.returncode = rc


class FakeRunner:
    def __init__(self, rt):
        self.rt = rt

    def run(self, cmd):
        self.rt.calls.append(cmd)
        return Done(1)

    def http(self, url, timeout=3):
        return b"{}"

    def sleep(self, s):
        pass


class FakeRuntime:
    def __init__(self, env, agents, home_env):
        self.env, self._agents, self.home_env = env, agents, home_env
        self.runner = FakeRunner(self)
        self.calls, self.inputs = [], []

    def defined(self):
        return list(self._agents)

    def load(self, name):
        return self._agents[name]

    def get(self, volume, rel):
        return self.home_env.get(volume, "")

    def run(self, cmd, *, input=None, check=True):
        self.calls.append(cmd)
        self.inputs.append(input)
        if cmd[:3] == ["docker", "network", "inspect"]:
            return "172.17.0.1\n"
        return ""


def test_up_starts_a_locked_down_container(tmp_path):
    env = {"XDG_CONFIG_HOME": str(tmp_path)}
    agents = {"household": {"name": "household", "role": "household", "homelab_alerts": {"enabled": True}},
              "greg": {"name": "greg", "homelab_alerts": {"enabled": True}}}
    rt = FakeRuntime(env, agents, {"logos-home-household": "LOGOS_HOMELAB_ALERTS_TOKEN=tok\n",
                                   "logos-home-greg": "LOGOS_HOMELAB_ALERTS_TOKEN=gtok\n"})
    assert alh.AlertsHost(rt).up() is True
    (config,) = [i for i in rt.inputs if i]
    cfg = json.loads(config)
    assert list(cfg["agents"]) == ["household"] and cfg["agents"]["household"]["token"] == "tok"
    assert cfg["ingest_token"] == (tmp_path / "logos" / alh.INGEST_TOKEN_FILE).read_text().strip()
    (start,) = [c for c in rt.calls if c[:3] == ["docker", "run", "-d"]]
    for flag in ("--read-only", "--cap-drop", "ALL", "--user", "1000:1000", "--memory", "64m", "--dns", "127.0.0.1",
                 "--restart", "unless-stopped", "172.17.0.1:8102:8102", "0.0.0.0:8103:8103"):
        assert flag in start
    assert not any(cfg["ingest_token"] in part for part in start)       # never on the command line
    assert f"{alh.SERVICE_FILE}:/app/alerts_service.py:ro" in start


def test_ingest_bind_can_be_narrowed(tmp_path):
    env = {"XDG_CONFIG_HOME": str(tmp_path), alh.INGEST_BIND_ENV: "192.0.2.20"}
    rt = FakeRuntime(env, {"household": {"role": "household", "homelab_alerts": {"enabled": True}}},
                     {"logos-home-household": "LOGOS_HOMELAB_ALERTS_TOKEN=tok\n"})
    assert alh.AlertsHost(rt).up() is True
    (start,) = [c for c in rt.calls if c[:3] == ["docker", "run", "-d"]]
    assert "192.0.2.20:8103:8103" in start


def test_up_without_a_household_token_does_nothing(tmp_path):
    rt = FakeRuntime({"XDG_CONFIG_HOME": str(tmp_path)},
                     {"household": {"role": "household", "homelab_alerts": {"enabled": True}}}, {})
    assert alh.AlertsHost(rt).up() is False
    assert rt.calls == []
