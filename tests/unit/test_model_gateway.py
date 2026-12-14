"""Model gateway config and lifecycle (S2.9). No docker: everything goes through a fake runtime."""
import importlib.util
import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]


def _load(name):
    spec = importlib.util.spec_from_file_location(f"logos_{name}", REPO / "gateway" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


mg = _load("model_gateway")


@pytest.fixture
def paid_allowed(monkeypatch):
    """The paid-fallback code is kept for the future brain-free advisor; these tests run it
    with the brain-stays-local rule switched off."""
    monkeypatch.setattr(mg, "BRAIN_STAYS_LOCAL", False)


def agent(**model):
    return {"model": {"provider": "lmstudio", "base_url": "http://10.0.0.5:1234/v1", "default": "qwen/q",
                      "context_length": 65536, "gateway": True, **model}}


class TestConfig:
    def test_local_only(self):
        cfg = mg.build_config({"gary": {**agent(), "budget": {"monthly_usd": 7}}}, {"gary": "sk-bf-g"}, {})
        assert cfg["client"] == {"enforce_auth_on_inference": True}
        local = cfg["providers"]["lm-studio"]
        assert local["network_config"]["base_url"] == "http://10.0.0.5:1234"
        assert local["network_config"]["allow_private_network"] is True
        assert list(cfg["providers"]) == ["lm-studio"]
        vk = cfg["governance"]["virtual_keys"][0]
        assert (vk["id"], vk["value"]) == ("vk-gary", "sk-bf-g")
        assert [p["provider"] for p in vk["provider_configs"]] == ["lm-studio"]
        assert cfg["governance"]["budgets"] == [
            {"id": "budget-gary", "virtual_key_id": "vk-gary", "max_limit": 7.0, "reset_duration": "1M"}]

    def test_paid_provider_only_for_agents_that_allow_it(self, paid_allowed):
        agents = {"gary": agent(allow=["anthropic", "openai"]), "bela": agent()}
        cfg = mg.build_config(agents, {"gary": "k1", "bela": "k2"}, {"anthropic": "ANTHROPIC_API_KEY"})
        assert cfg["providers"]["anthropic"]["keys"][0]["value"] == "env.ANTHROPIC_API_KEY"
        by = {v["name"]: [p["provider"] for p in v["provider_configs"]] for v in cfg["governance"]["virtual_keys"]}
        assert by == {"agent-bela": ["lm-studio"], "agent-gary": ["lm-studio", "anthropic"]}   # openai has no key
        assert all(b["max_limit"] == mg.DEFAULT_MONTHLY_USD for b in cfg["governance"]["budgets"])

    def test_rejects_bad_input(self):
        with pytest.raises(ValueError, match="no agent"):
            mg.build_config({}, {}, {})
        with pytest.raises(ValueError, match="one local model server"):
            mg.build_config({"a": agent(), "b": agent(base_url="http://10.0.0.6:1234/v1")}, {"a": "k", "b": "k"}, {})
        with pytest.raises(ValueError, match="above 0"):
            mg.build_config({"a": {**agent(), "budget": {"monthly_usd": 0}}}, {"a": "k"}, {})

    def test_helpers(self):
        assert mg.paid_providers("# c\nANTHROPIC_API_KEY=x\nOPENAI_API_KEY=\nOTHER=1\n") == {"anthropic": "ANTHROPIC_API_KEY"}
        assert mg.gateway_model(agent()) == "lm-studio/qwen/q"
        assert mg.gateway_model(agent(default="anthropic/claude-x", allow=["anthropic"])) == "anthropic/claude-x"
        assert mg.gateway_model(agent(default="anthropic/claude-x")) == "lm-studio/anthropic/claude-x"
        assert mg.uses_gateway(agent()) and not mg.uses_gateway({"model": {}})
        assert mg.keys_file({"LOGOS_MODELS_ENV": "/x/m.env"}) == Path("/x/m.env")
        assert mg.keys_file({"HOME": "/h"}) == Path("/h/.config/logos/models.env")


class Done:
    def __init__(self, returncode=0, stdout=""):
        self.returncode, self.stdout, self.stderr = returncode, stdout, ""


class FakeRunner:
    def __init__(self):
        self.calls, self.config, self.volume, self.container, self.label = [], None, False, False, ""

    def run(self, argv, *, input=None, text=True):
        self.calls.append(list(argv))
        a = " ".join(argv)
        if a.startswith("docker volume inspect"):
            return Done(0 if self.volume else 1)
        if "cat /v/config.json" in a:
            return Done(0, self.config) if self.config is not None else Done(1)
        return Done()

    def http(self, url, **kw):
        return b"{}"

    def sleep(self, s):
        pass


class FakeRuntime:
    def __init__(self, tmp_path, defs):
        self.runner, self.defs = FakeRunner(), defs
        self.env = {"LOGOS_MODELS_ENV": str(tmp_path / "models.env")}

    def run(self, cmd, *, input=None, check=True):
        a = " ".join(cmd)
        self.runner.calls.append(list(cmd))
        if a.startswith("docker network inspect"):
            return "172.17.0.1\n"
        if a.startswith("docker ps"):
            return "logos-models\n" if self.runner.container else ""
        if a.startswith("docker volume create"):
            self.runner.volume = True
        if "cat > /v/config.json" in a:
            self.runner.config = input
        if a.startswith("docker run -d"):
            self.runner.container = True
            self.runner.label = next(c for c in cmd if c.startswith("logos.models.keys=")).split("=", 1)[1]
        if a.startswith("docker inspect"):
            return self.runner.label
        return ""

    def defined(self):
        return sorted(self.defs)

    def load(self, name):
        return self.defs[name]

    def get(self, vol, rel):
        return f"API_SERVER_KEY=x\nLOGOS_MODEL_KEY=sk-bf-{vol}\n"


class TestLifecycle:
    def test_up_is_idempotent_and_restarts_on_change(self, tmp_path, paid_allowed):
        rt = FakeRuntime(tmp_path, {"gary": agent(), "plain": {"model": {"base_url": "http://x/v1"}}})
        gw = mg.ModelGateway(rt)
        assert gw.up() is True
        cfg = json.loads(rt.runner.config)
        assert [v["value"] for v in cfg["governance"]["virtual_keys"]] == ["sk-bf-logos-home-gary"]
        start = next(c for c in rt.runner.calls if c[:3] == ["docker", "run", "-d"])
        assert "172.17.0.1:8089:8080" in start and start[-1] == mg.IMAGE and "--env-file" not in start
        assert gw.up() is False                                   # nothing changed
        rt.defs["gary"]["budget"] = {"monthly_usd": 9}
        assert gw.up() is True                                    # budget changed
        (tmp_path / "models.env").write_text("ANTHROPIC_API_KEY=sk-ant-test\n")
        assert gw.up() is True                                    # provider key added
        start = [c for c in rt.runner.calls if c[:3] == ["docker", "run", "-d"]][-1]
        assert start[start.index("--env-file") + 1] == str(tmp_path / "models.env")
        assert "sk-ant-test" not in rt.runner.config
        assert gw.base_url() == "http://172.17.0.1:8089/v1"
        assert "gary: $9.00 a month, may use local" in gw.status()

    def test_missing_agent_key(self, tmp_path):
        rt = FakeRuntime(tmp_path, {"gary": agent()})
        rt.get = lambda vol, rel: ""
        with pytest.raises(ValueError, match="has a key yet"):
            mg.ModelGateway(rt).up()


class TestGuard:
    class Rt:
        def __init__(self, running=False, label=""):
            self.calls, self.running, self.label = [], running, label

        def run(self, cmd, *, input=None, check=True):
            self.calls.append(list(cmd))
            a = " ".join(cmd)
            if a.startswith("docker network inspect"):
                return "172.17.0.1\n"
            if a.startswith("docker ps"):
                return "logos-model-guard\n" if self.running else ""
            if a.startswith("docker inspect"):
                return self.label
            return ""

    def test_guard_starts_in_front_of_the_model_server(self):
        rt = self.Rt()
        url = mg.ModelGateway(rt).guard_up("http://10.0.0.5:1234/v1", "logos-agent:1")
        assert url == "http://172.17.0.1:8094"                 # Bifrost adds /v1 itself
        run = next(c for c in rt.calls if c[:3] == ["docker", "run", "-d"])
        assert "GUARD_UPSTREAM=http://10.0.0.5:1234" in run and "172.17.0.1:8094:8094" in run
        assert run[-3:] == ["python3", "logos-agent:1", "/app/model_guard.py"] and "--read-only" in run

    def test_guard_gets_the_pc_thinking_levels(self, monkeypatch):
        from gateway import model_pc
        monkeypatch.setattr(model_pc, "thinking_levels", lambda: {"qwen/four-low": "low"})
        rt = self.Rt()
        mg.ModelGateway(rt).guard_up("http://10.0.0.5:1234/v1", "logos-agent:1")
        run = next(c for c in rt.calls if c[:3] == ["docker", "run", "-d"])
        assert 'GUARD_PC_THINKING={"qwen/four-low": "low"}' in run
        monkeypatch.setattr(model_pc, "thinking_levels", lambda: {})
        rt = self.Rt()
        mg.ModelGateway(rt).guard_up("http://10.0.0.5:1234/v1", "logos-agent:1")
        assert not [x for x in next(c for c in rt.calls if c[:3] == ["docker", "run", "-d"]) if "GUARD_PC_THINKING" in x]

    def test_guard_is_left_alone_when_nothing_changed(self):
        first = self.Rt()
        mg.ModelGateway(first).guard_up("http://10.0.0.5:1234/v1", "logos-agent:1")
        stamp = next(c for c in first.calls if c[:3] == ["docker", "run", "-d"])
        label = next(x for x in stamp if x.startswith("logos.guard.stamp=")).split("=", 1)[1]
        again = self.Rt(running=True, label=label)
        mg.ModelGateway(again).guard_up("http://10.0.0.5:1234/v1", "logos-agent:1")
        assert not [c for c in again.calls if c[:3] == ["docker", "run", "-d"]]

    def test_config_sends_local_calls_to_the_guard(self):
        cfg = mg.build_config({"gary": agent()}, {"gary": "sk-bf-x"}, {}, "http://172.17.0.1:8094")
        assert cfg["providers"]["lm-studio"]["network_config"]["base_url"] == "http://172.17.0.1:8094"


PAID = {"anthropic": "ANTHROPIC_API_KEY", "openrouter": "OPENROUTER_API_KEY"}


def chained(fallbacks, monthly=5):
    a = agent()
    a["model"]["fallbacks"] = fallbacks
    a["budget"] = {"monthly_usd": monthly}
    return a


@pytest.mark.usefixtures("paid_allowed")
class TestFallbacks:
    def test_chain_keeps_order_and_shares_the_budget(self):
        chain = mg.fallback_chain(chained([{"model": "anthropic/claude-haiku-5-5", "monthly_usd": 4},
                                           "openrouter/google/gemini-2.5-flash-lite"]), PAID)
        assert chain == [{"provider": "anthropic", "model": "claude-haiku-5-5", "monthly_usd": 4.0},
                         {"provider": "openrouter", "model": "google/gemini-2.5-flash-lite", "monthly_usd": 1.0}]
        equal = mg.fallback_chain(chained(["anthropic/a", "openrouter/b/c"], monthly=3), PAID)
        assert [c["monthly_usd"] for c in equal] == [1.5, 1.5]

    def test_a_provider_without_a_key_is_left_out(self):
        chain = mg.fallback_chain(chained(["anthropic/a", "openrouter/b"]), {"openrouter": "OPENROUTER_API_KEY"})
        assert chain == [{"provider": "openrouter", "model": "b", "monthly_usd": 5.0}]
        assert mg.fallback_chain(chained(["anthropic/a"]), {}) == []
        assert mg.fallback_chain(agent(), PAID) == []

    def test_amounts_must_fit_inside_the_agents_total(self):
        with pytest.raises(ValueError, match="add up to more"):
            mg.fallback_chain(chained([{"model": "anthropic/a", "monthly_usd": 4},
                                       {"model": "openrouter/b", "monthly_usd": 2}]), PAID)
        with pytest.raises(ValueError, match="add up to more"):
            mg.fallback_chain(chained([{"model": "anthropic/a", "monthly_usd": 5}, "openrouter/b"]), PAID)
        with pytest.raises(ValueError, match="must be <provider>/<model>"):
            mg.fallback_chain(chained(["mystery/model"]), PAID)
        with pytest.raises(ValueError, match="must be <provider>/<model>"):
            mg.fallback_chain(chained(["anthropic"]), PAID)

    def test_config_puts_the_limit_on_each_paid_provider_never_on_the_key(self):
        cfg = mg.build_config({"gary": chained([{"model": "anthropic/claude-haiku-5-5", "monthly_usd": 4},
                                                "openrouter/google/gemini-2.5-flash-lite"])},
                              {"gary": "sk-bf-x"}, PAID)
        gov = cfg["governance"]
        assert gov["budgets"] == []                      # a key-wide limit would also refuse the free local model
        local, anthropic, openrouter = gov["virtual_keys"][0]["provider_configs"]
        assert local == {"provider": "lm-studio", "weight": 1.0, "allowed_models": ["*"], "key_ids": ["*"]}
        assert anthropic["allowed_models"] == ["claude-haiku-5-5"]
        assert anthropic["budgets"] == [{"id": "budget-gary-anthropic", "max_limit": 4.0, "reset_duration": "1M"}]
        assert openrouter["budgets"] == [{"id": "budget-gary-openrouter", "max_limit": 1.0, "reset_duration": "1M"}]
        rule = gov["routing_rules"][0]
        assert rule["fallbacks"] == ["anthropic/claude-haiku-5-5", "openrouter/google/gemini-2.5-flash-lite"]
        assert (rule["scope"], rule["scope_id"], rule["targets"]) == ("virtual_key", "vk-gary", [{"weight": 1.0}])
        assert rule["cel_expression"] == 'provider == "lm-studio"'
        assert mg.budget_ids(cfg) == ["budget-gary-anthropic", "budget-gary-openrouter"]

    def test_two_models_from_one_provider_share_one_limit(self):
        cfg = mg.build_config({"gary": chained(["anthropic/small", "anthropic/large"], monthly=4)},
                              {"gary": "sk-bf-x"}, PAID)
        _local, anthropic = cfg["governance"]["virtual_keys"][0]["provider_configs"]
        assert anthropic["allowed_models"] == ["small", "large"]
        assert anthropic["budgets"][0]["max_limit"] == 4.0

    def test_without_fallbacks_the_config_is_as_before(self):
        cfg = mg.build_config({"gary": agent()}, {"gary": "sk-bf-x"}, PAID)
        assert "routing_rules" not in cfg["governance"]
        assert [b["id"] for b in cfg["governance"]["budgets"]] == ["budget-gary"]
        assert mg.budget_ids(cfg) == ["budget-gary"]


def _no_dns(name, port):
    raise AssertionError(f"looked up {name}: an address or a local name needs no lookup")


class TestBrainStaysLocal:
    def test_every_kind_of_way_out_is_refused(self):
        assert mg.BRAIN_STAYS_LOCAL is True
        assert mg.local_only_problems("gary", agent()) == []
        cases = {
            "model.fallbacks": agent(fallbacks=["anthropic/claude-haiku-5-5"]),
            "model.allow": agent(allow=["anthropic"]),
            "model provider key": {**agent(), "providers": ["anthropic"]},
            "not a local model server": agent(provider="anthropic"),
            "consolidation.model": {**agent(), "consolidation": {"model": "anthropic/claude-sonnet-5-5"}},
            "digest.provider": {**agent(), "digest": {"provider": "openai"}},
        }
        for words, definition in cases.items():
            problems = " ".join(mg.local_only_problems("gary", definition))
            assert words in problems, words
            with pytest.raises(ValueError, match="brain stays local"):
                mg.build_config({"gary": definition}, {"gary": "k"}, {"anthropic": "ANTHROPIC_API_KEY"})

    def test_the_model_server_must_be_in_the_house(self):
        """model.base_url: this machine, the LAN or the tailnet; a public address is refused (privacy audit, 4 Dec)."""
        for fine in ("http://127.0.0.1:1234/v1", "http://localhost:1234", "http://10.0.0.5:1234/v1",
                     "http://192.168.50.20:1234/v1", "http://172.17.0.1:8094", "http://100.101.102.103:1234/v1",
                     "http://169.254.1.2:1234", "http://[::1]:1234", "http://[fd7a:115c:a1e0::1]:1234",
                     "http://lmstudio:1234/v1", "http://gpu.local:1234", "http://host.docker.internal:1234",
                     "http://box.home.arpa:1234/v1", "", None):
            assert mg.model_server_problem(fine, resolve=_no_dns) is None, fine
            assert mg.local_only_problems("gary", agent(base_url=fine)) == [] or fine in ("", None), fine
        for public in ("http://8.8.8.8:1234/v1", "https://1.1.1.1/v1", "http://[2001:4860:4860::8888]:1234",
                       "http://[::ffff:8.8.8.8]:1234", "http://100.128.0.1:1234"):
            problem = mg.model_server_problem(public, resolve=_no_dns)
            assert problem and "public address" in problem, public
            assert "public address" in " ".join(mg.local_only_problems("gary", agent(base_url=public)))
            with pytest.raises(ValueError, match="brain stays local.*public address"):
                mg.require_local_only("gary", agent(base_url=public))

    def test_a_name_is_checked_by_what_it_resolves_to(self):
        table = {"gpu.tail1234.ts.net": ["100.90.1.2"], "models.example.org": ["93.184.216.35", "10.0.0.1"],
                 "lan.example.org": ["192.168.50.5", "fd00::5"], "api.example.com": ["93.184.216.34"]}

        def resolve(name, port):
            if name not in table:
                raise OSError("no such name")
            return [(0, 0, 0, "", (a, 0)) for a in table[name]]
        assert mg.model_server_problem("http://gpu.tail1234.ts.net:1234/v1", resolve=resolve) is None
        assert mg.model_server_problem("http://lan.example.org:1234", resolve=resolve) is None
        assert "public address (93.184.216.35)" in mg.model_server_problem("https://models.example.org/v1", resolve=resolve)
        assert "public address" in mg.model_server_problem("https://api.example.com/v1", resolve=resolve)
        assert "could not be looked up" in mg.model_server_problem("http://nowhere.example.net:1234", resolve=resolve)

    def test_tool_credentials_are_not_model_keys(self):
        assert mg.local_only_problems("gary", {**agent(), "providers": ["github"]}) == []

    def test_a_key_in_models_env_configures_no_paid_provider(self):
        cfg = mg.build_config({"gary": agent()}, {"gary": "k"}, {"anthropic": "ANTHROPIC_API_KEY"})
        assert set(cfg["providers"]) == {mg.LOCAL_PROVIDER}
        assert "routing_rules" not in cfg["governance"]
        configs = cfg["governance"]["virtual_keys"][0]["provider_configs"]
        assert [c["provider"] for c in configs] == [mg.LOCAL_PROVIDER]

    def test_the_gateway_container_never_gets_the_keys(self, tmp_path):
        rt = FakeRuntime(tmp_path, {"gary": agent()})
        (tmp_path / "models.env").write_text("ANTHROPIC_API_KEY=sk-ant-test\n")
        assert mg.ModelGateway(rt).up() is True
        start = next(c for c in rt.runner.calls if c[:3] == ["docker", "run", "-d"])
        assert "--env-file" not in start and "sk-ant-test" not in " ".join(start)


def test_every_agent_in_the_repo_is_local_only():
    import yaml
    for path in sorted((REPO / "agents").glob("*.yaml")):
        if path.stem.endswith(".local"):
            continue
        definition = yaml.safe_load(path.read_text())
        if definition.get("sandbox") is False:
            continue
        assert mg.local_only_problems(path.stem, definition) == [], path.name


def test_one_off_calls_go_to_the_local_model_server_whatever_it_is():
    """The page reader and Tidy formatting: the model guard when the gateway is on, else the server itself."""
    local = {"provider": "lmstudio", "default": "qwen-local", "base_url": "http://192.0.2.117:8080/v1"}
    assert mg.local_chat_url(local, "") == "http://192.0.2.117:8080/v1/chat/completions"
    assert mg.local_chat_url({**local, "gateway": True}, "172.17.0.1") == "http://172.17.0.1:8094/v1/chat/completions"
    assert mg.local_chat_url({"provider": "anthropic", "default": "claude-x"}, "172.17.0.1") == ""   # never paid
    assert mg.local_chat_url({**local, "default": ""}, "") == ""
    assert mg.local_chat_url({"provider": "lmstudio", "default": "m"}, "") == ""                    # nowhere to send it


def test_a_slow_local_model_is_not_cut_off_mid_reply():
    cfg = mg.build_config({"gary": agent()}, {"gary": "sk-bf-x"}, {}, "http://172.17.0.1:8094")
    net = cfg["providers"]["lm-studio"]["network_config"]
    assert net["stream_idle_timeout_in_seconds"] == net["default_request_timeout_in_seconds"] == 900
    assert 5 <= net["stream_idle_timeout_in_seconds"] <= 3600        # Bifrost's accepted range


def test_left_over_providers_are_removed_from_bifrosts_database(tmp_path):
    import sqlite3, subprocess, sys as _sys
    v = tmp_path / "v"
    v.mkdir()
    db = sqlite3.connect(v / "config.db")
    db.executescript("""
        create table config_providers (id integer, name text);
        create table config_keys (id integer, name text, provider_id integer, provider text);
        create table config_models (id integer, provider_id integer, name text);
        create table governance_virtual_key_provider_configs (id integer, virtual_key_id text, provider text);
        create table governance_virtual_key_provider_config_keys (table_virtual_key_provider_config_id integer, table_key_id integer);
        create table routing_targets (rule_id text, provider text, model text, key_id text);
        insert into config_providers values (1, 'lm-studio'), (14, 'anthropic');
        insert into config_keys values (1, 'local', 1, 'lm-studio'), (2, 'anthropic-key', 14, 'anthropic');
        insert into governance_virtual_key_provider_configs values (10, 'vk-gary', 'lm-studio'), (11, 'vk-gary', 'anthropic');
        insert into governance_virtual_key_provider_config_keys values (10, 1), (11, 2);
        insert into routing_targets values ('r', 'anthropic', 'claude', '2');
    """)
    db.commit()
    script = mg.PRUNE_PROVIDERS.replace("/v/config.db", str(v / "config.db"))
    out = subprocess.run([_sys.executable, "-c", script, '["lm-studio"]'], capture_output=True, text=True, check=True)
    assert "removed left-over provider anthropic" in out.stdout
    assert db.execute("select name from config_providers").fetchall() == [("lm-studio",)]
    assert db.execute("select name from config_keys").fetchall() == [("local",)]
    assert db.execute("select provider from governance_virtual_key_provider_configs").fetchall() == [("lm-studio",)]
    assert db.execute("select * from governance_virtual_key_provider_config_keys").fetchall() == [(10, 1)]
    assert db.execute("select count(*) from routing_targets").fetchone() == (0,)
