"""Models › Manage: every agent's model changed in one go (gateway/agents_model.py)."""
import asyncio
import json

import pytest
import yaml
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import agent_settings as S
from gateway import agent_settings_api as A
from gateway import agents_model as am
from gateway import testing_ground as tg
from tests.unit.test_agent_runtime import AGENT_YAML, FakeRunner, repo, rt  # noqa: F401  (repo is a fixture)

LISTING = {"data": [
    {"id": "some/model", "type": "vlm", "state": "loaded", "max_context_length": 262144, "loaded_context_length": 65536},
    {"id": "other/model", "type": "vlm", "state": "not-loaded", "max_context_length": 262144},
    {"id": "nomic-embed", "type": "embeddings", "state": "not-loaded", "max_context_length": 2048},
]}


@pytest.fixture
def runtime(repo):
    """alpha and beta answer on the model server; bench is the tests' agent; gamma's model is fixed on this machine."""
    agents = repo / "agents"
    base = yaml.safe_load(AGENT_YAML)
    for name, extra in (("beta", {}), ("gamma", {}), ("bench", {"role": "test"})):
        agents.joinpath(f"{name}.yaml").write_text(yaml.safe_dump({**base, "name": name, "display_name": name.title(), **extra}))
    agents.joinpath("gamma.local.yaml").write_text("model: {default: some/model}\n")
    runner = FakeRunner()
    runner.http_response = json.dumps(LISTING).encode()
    return rt(repo, runner, env={"HOME": str(repo), "XDG_CONFIG_HOME": str(repo / ".test-config")})


def test_the_agents_a_switch_is_for_and_what_is_offered(runtime):
    v = am.view(runtime, None)
    assert [a["name"] for a in v["agents"]] == ["alpha", "beta", "gamma"]             # not the tests' agent
    assert v["current"] == "some/model" and v["mixed"] is False and v["server_up"] is True
    assert [c["id"] for c in v["choices"]] == ["some/model", "other/model"]            # chat models, the loaded one first
    assert "gamma.local.yaml" in next(a for a in v["agents"] if a["name"] == "gamma")["fixed"]


def test_every_agent_is_set_as_on_its_own_page_and_a_fixed_one_is_left(runtime, repo):
    (repo / "agents" / "all.local.yaml").write_text("model: {default: some/model}\nstreaming: {enabled: true}\n")
    kept = am.set_all(runtime, "other/model", "gary")
    assert kept["alpha"] == "" and kept["beta"] == "" and "gamma.local.yaml" in kept["gamma"] and "bench" not in kept
    assert runtime.load("alpha")["model"]["default"] == "other/model" == runtime.load("beta")["model"]["default"]
    assert runtime.load("gamma")["model"]["default"] == "some/model"
    assert S.overlay(runtime.env, "alpha")["model"]["default"] == "other/model"       # its own setting: changeable again there
    assert "model" not in A.locked(runtime, "alpha")
    # the model fixed for all of them is taken out (it would win), the file's other keys are kept
    assert yaml.safe_load((repo / "agents" / "all.local.yaml").read_text()) == {"streaming": {"enabled": True}}
    assert am.set_all(runtime, "other/model", "gary")["alpha"] == "same"              # again: nothing to restart
    with pytest.raises(S.Invalid, match="not on the model server"):
        am.set_all(runtime, "nomic-embed", "gary")


def test_the_api_switches_restarts_one_at_a_time_and_tells_the_testing_ground(runtime, tmp_path, monkeypatch):
    from gateway import dashboard_api

    class Db:
        def get_user_by_id(self, uid):
            return {"username": uid}
    monkeypatch.setattr(dashboard_api, "auth_db", Db())
    role = {"v": "admin"}

    @web.middleware
    async def as_user(request, handler):
        request["current_user"] = {"sub": "gary", "role": role["v"]}
        return await handler(request)

    audits, ups, running = [], [], {"n": 0, "most": 0}
    monkeypatch.setattr(A.auth_db, "write_audit_log", lambda *a, **k: audits.append((a, k)))

    async def is_busy(app, rt_, name):
        return False

    async def run_up(rt_, name, job, extra=(), reason=""):
        running["n"] += 1
        running["most"] = max(running["most"], running["n"])
        await asyncio.sleep(0.02)
        running["n"] -= 1
        ups.append(name)
        return 0
    monkeypatch.setattr(A, "is_busy", is_busy)
    monkeypatch.setattr(A, "run_up", run_up)
    monkeypatch.setattr(A, "POLL_S", 0.01)
    monkeypatch.setattr(runtime, "is_stopped", lambda name: name == "beta")
    store = tg.Store(tmp_path / "logos")
    store.save_settings({**tg.DEFAULTS, "on": True, "candidates": ["other/model"]})
    store.save_proposal({"id": "p", "state": "open", "current": "some/model", "candidate": "other/model"})

    class Backend:
        pass
    Backend.runtime = runtime
    app = web.Application(middlewares=[as_user])
    app["sandbox_backend"], app["testing_ground_store"] = Backend(), store
    am.register(app)

    async def flow():
        async with TestClient(TestServer(app)) as c:
            c.session.cookie_jar.update_cookies({"csrf_token": "t"})
            h = {"X-CSRF-Token": "t"}
            role["v"] = "user"
            assert (await c.get("/api/v2/models/agents-model")).status == 403
            assert (await c.post("/api/v2/models/agents-model", json={"model": "other/model"}, headers=h)).status == 403
            role["v"] = "admin"
            v = await (await c.get("/api/v2/models/agents-model")).json()
            assert v["current"] == "some/model" and v["job"] is None
            r = await c.post("/api/v2/models/agents-model", json={"model": "not/there"}, headers=h)
            assert r.status == 400 and "not on the model server" in (await r.json())["error"]
            r = await c.post("/api/v2/models/agents-model", json={"model": "other/model"}, headers=h)
            v = await r.json()
            assert r.status == 202 and v["current"] == "other/model" and v["job"]["state"] == "restarting"
            again = await c.post("/api/v2/models/agents-model", json={"model": "some/model"}, headers=h)
            assert again.status == 409
            for _ in range(200):
                v = await (await c.get("/api/v2/models/agents-model")).json()
                if v["job"]["state"] == "done":
                    break
                await asyncio.sleep(0.01)
            return v
    v = asyncio.run(flow())
    assert v["job"]["agents"]["alpha"] == "switched" and v["job"]["agents"]["beta"] == "stopped: switched when started"
    assert "gamma.local.yaml" in v["job"]["agents"]["gamma"]
    assert ups == ["alpha"] and running["most"] == 1
    assert store.settings()["candidates"] == [] and store.settings()["on"] is False       # it is the one in use now
    assert store.proposal() is None or store.proposal().get("state") == "by_hand"
    assert any(a[0][1] == "agents_model" for a in audits)
