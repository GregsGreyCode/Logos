"""Agent settings (story E6): the private overlay, its checks, and the dashboard's endpoints."""
import asyncio
import json

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import agent_settings as S
from gateway import agent_settings_api as api
from gateway.lib.redact import redact_sensitive_text
from tests.unit.test_agent_runtime import FakeRunner, repo, rt  # noqa: F401  (repo is a fixture)

LISTING = {"data": [
    {"id": "some/model", "type": "vlm", "state": "loaded", "max_context_length": 262144, "loaded_context_length": 65536},
    {"id": "small/model", "type": "llm", "state": "not-loaded", "max_context_length": 32768},
    {"id": "nomic-embed", "type": "embeddings", "state": "not-loaded", "max_context_length": 2048},
]}


@pytest.fixture
def env(repo):
    return {"HOME": str(repo), "XDG_CONFIG_HOME": str(repo / ".test-config")}


def runtime(repo, env, runner=None):
    return rt(repo, runner, env=env)


# ── where it lives, and what it may set ──────────────────────────────────────────────────────

def test_overlay_lives_outside_the_repo_and_keeps_only_allowed_keys(repo, env):
    path = S.agent_dir(env, "alpha")
    assert path == repo / ".test-config" / "logos" / "agents" / "alpha"
    assert S.agent_dir({"LOGOS_AGENT_SETTINGS": "/x"}, "alpha") == __import__("pathlib").Path("/x/alpha")
    path.mkdir(parents=True)
    (path / "settings.yaml").write_text("display_name: Al\nowners: [mallory]\npolicy: /tmp/open.yaml\n"
                                        "model: {default: x/y, provider: openai, base_url: http://evil}\n")
    assert S.overlay(env, "alpha") == {"display_name": "Al", "model": {"default": "x/y"}}
    with pytest.raises(S.Invalid):
        S.agent_dir(env, "../etc")


def test_save_overlay_is_private_and_an_empty_one_removes_the_file(repo, env):
    S.save_overlay(env, "alpha", {"display_name": "Al", "owners": ["x"]})
    f = S.agent_dir(env, "alpha") / "settings.yaml"
    assert f.stat().st_mode & 0o777 == 0o600 and f.parent.stat().st_mode & 0o777 == 0o700
    assert "owners" not in f.read_text()
    S.save_overlay(env, "alpha", {})
    assert not f.exists()


def test_load_lays_the_overlay_under_the_local_files(repo, env):
    r = runtime(repo, env)
    S.save_overlay(env, "alpha", {"display_name": "Al", "voice_echo": True, "model": {"default": "small/model"}})
    a = r.load("alpha")
    assert a["display_name"] == "Al" and a["voice_echo"] is True
    assert a["model"] == {"provider": "lmstudio", "base_url": "http://10.0.0.5:1234/v1", "default": "small/model",
                          "context_length": 65536}
    assert r.load("alpha", settings=False)["display_name"] == "Alpha agent"
    (repo / "agents" / "alpha.local.yaml").write_text("display_name: By hand\n")
    assert r.load("alpha")["display_name"] == "By hand"                  # a hand edit on the machine wins
    assert api.locked(r, "alpha") == {"display_name": "Set on this machine in agents/alpha.local.yaml, which comes first."}


def test_soul_text_takes_the_dashboard_soul_before_the_shared_rules(repo, env):
    r = runtime(repo, env)
    agent = r.load("alpha")
    assert r.soul_text(agent).startswith("You are Alpha.\n\nShared brain rules.")
    S.save_soul(env, repo, agent, "You are Al, and brief.\n", "gary")
    assert r.soul_text(agent) == "You are Al, and brief.\n\nShared brain rules.\n\nJudgement rules.\n"
    assert (repo / "souls" / "general" / "soul.md").read_text() == "You are Alpha.\n\n"     # the repo is untouched


def test_up_without_model_load_never_asks_lm_studio_and_notes_what_it_used(repo, env, capsys):
    runner = FakeRunner()
    r = runtime(repo, env, runner)
    assert r.up("alpha", load_model=False) == 0
    assert not any("1234" in c[0] for c in runner.http_calls)
    assert "not checked or loaded (--no-model-load)" in capsys.readouterr().out
    assert not S.agent_dir(env, "alpha").exists()                      # nobody changed it: no folder
    S.save_overlay(env, "alpha", {"display_name": "Al"})
    assert S.pending(env, "alpha")
    assert r.up("alpha", load_model=False) == 0
    assert not S.pending(env, "alpha")
    S.save_overlay(env, "alpha", {"display_name": "Al 2"})
    assert S.pending(env, "alpha")


def test_cli_passes_no_model_load(monkeypatch):
    import importlib.util
    from importlib.machinery import SourceFileLoader
    from pathlib import Path
    loader = SourceFileLoader("logos_agent_cli_e6", str(Path(__file__).resolve().parents[2] / "scripts" / "logos-agent"))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(mod)
    seen = []

    class RT:
        def __init__(self, repo): pass
        def up(self, name, load_model=True, as_built=False): seen.append((name, load_model)); return 0

    class Module:
        AgentRuntime = RT
        AgentRuntimeError = RuntimeError
    monkeypatch.setattr(mod, "_runtime_module", lambda: Module)
    assert mod.main(["x", "up", "dev", "--no-model-load"]) == 0 and mod.main(["x", "up", "dev"]) == 0
    assert seen == [("dev", False), ("dev", True)]
    assert mod.main(["x", "up", "dev", "--frobnicate"]) == 2


# ── the soul: checks, history, restore, reset ────────────────────────────────────────────────

def test_check_soul_limits_and_refuses_secrets():
    assert S.check_soul("Hi\r\nthere  \n\n") == "Hi\nthere\n"
    for bad in ("", "   \n", "x" * (S.SOUL_LIMIT + 1), "bell\x07", 42):
        with pytest.raises(S.Invalid):
            S.check_soul(bad)
    with pytest.raises(S.Invalid, match="password or key"):
        S.check_soul("Use the key sk-ant-api03-abcdefghijklmnopqrstuvwxyz0123456789 for things.", redact_sensitive_text)
    assert S.check_soul("Be kind.", redact_sensitive_text) == "Be kind.\n"


def test_history_keeps_versions_restores_and_resets(repo, env):
    agent = runtime(repo, env).load("alpha")
    t = [1_800_000_000 + i * 60 for i in range(40)]
    S.save_soul(env, repo, agent, "One.\n", "gary", now=t[1])
    S.save_soul(env, repo, agent, "Two.\n", "bela", now=t[2])
    assert S.save_soul(env, repo, agent, "Two.\n", "bela", now=t[3]) is None        # unchanged: nothing kept
    rows = S.history(env, "alpha")
    assert [r["what"] for r in rows] == ["edited", "edited", "default"]
    assert [S.history_text(env, "alpha", r["id"]) for r in rows] == ["Two.\n", "One.\n", "You are Alpha.\n\n"]
    assert rows[0]["by"] == "bela" and rows[0]["chars"] == 5
    S.save_soul(env, repo, agent, S.history_text(env, "alpha", rows[1]["id"]), "gary", "restored", now=t[4])
    assert S.own_soul(repo, env, agent) == "One.\n" and S.history(env, "alpha")[0]["what"] == "restored"
    S.reset_soul(env, repo, agent, "gary", now=t[5])
    assert S.soul_file(env, "alpha") is None and S.own_soul(repo, env, agent) == "You are Alpha.\n\n"
    assert S.reset_soul(env, repo, agent, "gary") is None
    S.save_soul(env, repo, agent, "Three.\n", "gary", now=t[6])
    S.save_soul(env, repo, agent, "You are Alpha.\n\n", "gary", now=t[7])            # the default text = reset
    assert S.soul_file(env, "alpha") is None
    for i in range(30):
        S.save_soul(env, repo, agent, f"V{i}.\n", "gary", now=t[8] + i)
    kept = S.history(env, "alpha")
    assert len(kept) == S.HISTORY_KEEP
    assert len(list((S.agent_dir(env, "alpha") / "history").glob("*.md"))) == S.HISTORY_KEEP
    with pytest.raises(S.Invalid):
        S.history_text(env, "alpha", "../../settings")


# ── chat settings and the model ──────────────────────────────────────────────────────────────

def test_display_and_speaker_names():
    assert S.check_display_name("  Juno's   agent ") == "Juno's agent"
    for bad in ("", "x" * 41, "<script>", "a\x00b"):
        with pytest.raises(S.Invalid):
            S.check_display_name(bad)
    assert S.check_speaker_name("Aunt May", {}) == "Aunt May" and S.check_speaker_name("Zoé", {}) == "Zoé"
    for bad in ("", "R2D2", "one two three", "x", "Hey!"):
        with pytest.raises(S.Invalid):
            S.check_speaker_name(bad, {})
    with pytest.raises(S.Invalid, match="already wakes Household"):
        S.check_speaker_name("home", {S.wake_key("Hey Home"): "Household"})


def test_model_choices_and_guard_rails():
    choices = S.model_choices(LISTING)
    assert [c["id"] for c in choices] == ["some/model", "small/model"]          # loaded first; no embeddings
    current = {"default": "some/model", "context_length": 65536, "vision": True}
    with pytest.raises(S.Invalid, match="not on the model server"):
        S.check_model({"default": "nope"}, choices, current, {})
    with pytest.raises(S.Invalid, match="at most 32,768"):
        S.check_model({"default": "small/model", "context_length": 65536}, choices, current, {})
    with pytest.raises(S.Invalid, match="sizes listed"):
        S.check_model({"default": "some/model", "context_length": 12345}, choices, current, {})
    block, warns = S.check_model({"default": "small/model", "context_length": 16384}, choices, current, {})
    assert block == {"default": "small/model", "context_length": 16384, "vision": False}
    assert [w["confirm"] for w in warns] == [True, False, False]                # not loaded; small; no photos
    _, warns = S.check_model({"default": "some/model", "context_length": 131072}, choices, current,
                             {"household": {"default": "some/model", "load_context_length": 96512}})
    assert warns[0]["confirm"] and "pauses household" in warns[0]["text"]
    assert S.check_model({"default": "some/model", "context_length": 65536}, choices, current, {})[1] == []

    assert "instructions and tools take a large part" in warns_text(S.check_model({"default": "small/model", "context_length": 16384}, choices, current, {})[1])


def warns_text(warns):
    return " | ".join(w["text"] for w in warns)


def test_a_window_below_what_the_agent_needs_has_to_be_agreed_to():
    from gateway import model_fit
    choices = S.model_choices(LISTING)
    current = {"default": "some/model", "context_length": 65536, "vision": True}
    floor = model_fit.window_need(50_000)
    assert floor["context_min"] == 68_608
    _, warns = S.check_model({"default": "some/model", "context_length": 32768}, choices, current, {}, floor=floor)
    short = [w for w in warns if "less than this agent needs" in w["text"]]
    assert len(short) == 1 and short[0]["confirm"] is True
    assert "32,768 tokens is less than this agent needs (68,608)" in short[0]["text"] and "take 50,000" in short[0]["text"]
    assert not any("is small" in w["text"] for w in warns)
    _, warns = S.check_model({"default": "some/model", "context_length": 131072}, choices, current, {}, floor=floor)
    assert not any("less than" in w["text"] for w in warns)
    _, warns = S.check_model({"default": "some/model", "context_length": "auto"}, choices, current, {}, floor=floor)
    assert not any("less than" in w["text"] for w in warns)


# ── the endpoints ────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def client(repo, env, monkeypatch):
    runner = FakeRunner()
    runner.http_response = json.dumps(LISTING).encode()
    r = runtime(repo, env, runner)
    who = {"id": "u1", "username": "gary", "display_name": "Gary", "role": "user"}
    owners = {"alpha": ["gary"]}
    audits = []
    from gateway import dashboard_api as d
    monkeypatch.setattr(d, "_user", lambda request: dict(who))
    monkeypatch.setattr(api.agent_chat, "sync_definitions", lambda runtime, db: dict(owners))
    monkeypatch.setattr(api.auth_db, "write_audit_log", lambda *a, **k: audits.append((a, k)))
    busy = {"left": 0}

    async def is_busy(app, runtime, name):
        busy["left"] -= 1
        return busy["left"] >= 0
    monkeypatch.setattr(api, "is_busy", is_busy)
    monkeypatch.setattr(api, "POLL_S", 0.01)
    ups = []

    async def run_up(runtime, name, job, extra=(), reason=""):
        ups.append(name)
        job["lines"].append(f"{name}: Ready")
        return 0
    monkeypatch.setattr(api, "run_up", run_up)

    class Backend:
        runtime = r

    def make():
        app = web.Application()
        app["sandbox_backend"] = Backend()
        api.register(app)
        return app
    return make, r, who, owners, audits, busy, ups, runner


def call(make, *steps):
    """Several requests against one app (so the restart job is still there for the next)."""
    async def go():
        out = []
        async with TestClient(TestServer(make())) as c:
            for step in steps:
                if callable(step):
                    await (step(c) if step.__code__.co_argcount else step())
                    continue
                method, path, body = (step + (None,))[:3]
                resp = await c.request(method, path, json=body, headers={"X-CSRF-Token": "t"}, cookies={"csrf_token": "t"})
                out.append((resp.status, await resp.json()))
        return out
    return asyncio.run(go())


def settled(path, within=10.0):
    """A step that waits until the job at ``path`` is no longer waiting or restarting (polled: a fixed
    sleep was flaky on a busy machine, e.g. "'restarting' == 'done'" in CI). Then until the job's task has ended
    too: the job says "done" before its people are told and the change logged (4 Dec: CI saw the previous notice)."""
    async def step(c):
        loop = asyncio.get_running_loop()
        end = loop.time() + within
        while loop.time() < end:
            resp = await c.get(path)
            if resp.status != 200 or (await resp.json()).get("state") not in api.RUNNING:
                break
            await asyncio.sleep(0.02)
        tasks = c.server.app.get("agent_settings_tasks") or set()
        if tasks:
            await asyncio.wait(set(tasks), timeout=max(0.1, end - loop.time()))
    return step


def test_settings_page_shows_soul_model_and_chat(client):
    make, r, *_ = client
    (status, view), = call(make, ("GET", "/api/v2/agents/alpha/settings"))
    assert status == 200
    assert view["soul"]["text"] == "You are Alpha.\n\n" and view["soul"]["custom"] is False
    assert view["model"]["default"] == "some/model" and view["model"]["server_up"] is True
    assert [c["id"] for c in view["model"]["choices"]] == ["some/model", "small/model"]
    assert view["chat"] == {"display_name": {"value": "Alpha agent", "default": "Alpha agent", "locked": None}}
    assert view["apply"] == {"state": "idle"} and view["pending"] is False


def test_only_owners_and_admins(client):
    make, r, who, owners, *_ = client
    who["username"] = "bela"
    assert call(make, ("GET", "/api/v2/agents/alpha/settings"))[0][0] == 404
    assert call(make, ("PUT", "/api/v2/agents/alpha/settings", {"display_name": "X"}))[0][0] == 404
    assert call(make, ("POST", "/api/v2/agents/alpha/settings/apply"))[0][0] == 404
    who["role"] = "admin"
    assert call(make, ("GET", "/api/v2/agents/alpha/settings"))[0][0] == 200
    assert call(make, ("GET", "/api/v2/agents/nobody/settings"))[0][0] == 404


def test_save_checks_everything_first_and_keeps_nothing_on_a_refusal(client, env):
    make, r, who, owners, audits, *_ = client
    (s, out), = call(make, ("PUT", "/api/v2/agents/alpha/settings", {"display_name": "Al", "soul": "x" * 9000}))
    assert s == 400 and "most is 8,000" in out["message"]
    assert S.overlay(env, "alpha") == {} and audits == []
    (s, out), = call(make, ("PUT", "/api/v2/agents/alpha/settings", {"display_name": "Al", "soul": "You are Al.\n"}))
    assert s == 200 and out["changed"] == ["display_name", "soul"] and out["pending"] is True
    assert out["soul"]["custom"] and out["chat"]["display_name"]["value"] == "Al"
    assert audits[-1][0][1] == "agent_settings" and audits[-1][1]["metadata"] == {"changed": ["display_name", "soul"]}
    assert "You are Al" not in json.dumps(audits)                         # the text is not in the audit log
    (s, out), = call(make, ("PUT", "/api/v2/agents/alpha/settings", {"display_name": "Alpha agent"}))
    assert "display_name" not in S.overlay(env, "alpha")                  # back to the definition's own
    (s, out), = call(make, ("PUT", "/api/v2/agents/alpha/settings", {"voice_echo": True}))
    assert s == 400 and "voice notes" in out["message"]


def test_model_change_asks_first_when_it_would_load_another_model(client, env):
    make, r, *_ = client
    (s, out), = call(make, ("PUT", "/api/v2/agents/alpha/settings", {"model": {"default": "small/model", "context_length": 32768}}))
    assert s == 409 and out["error"] == "confirm" and out["warnings"][0]["confirm"]
    assert S.overlay(env, "alpha") == {}
    (s, out), = call(make, ("PUT", "/api/v2/agents/alpha/settings",
                            {"model": {"default": "small/model", "context_length": 32768}, "confirm": True}))
    assert s == 200 and S.overlay(env, "alpha") == {"model": {"default": "small/model", "context_length": 32768, "vision": False}}
    assert r.load("alpha")["model"]["provider"] == "lmstudio"
    # A size picked is kept even when it is the definition's number (10 Dec): that number is only a fallback.
    (s, out), = call(make, ("PUT", "/api/v2/agents/alpha/settings", {"model": {"default": "some/model", "context_length": 65536}}))
    assert s == 200 and S.overlay(env, "alpha") == {"model": {"default": "some/model", "context_length": 65536}}
    (s, out), = call(make, ("PUT", "/api/v2/agents/alpha/settings", {"model": {"default": "some/model", "context_length": "auto"}}))
    assert s == 200 and S.overlay(env, "alpha") == {}       # the definition's own again, following the model


def test_the_window_follows_the_model_unless_a_size_was_picked(client, env):
    """10 Dec: the page said the definition's fallback number while the agent ran with the model's window."""
    make, r, *_ = client
    from gateway import local_models as lm
    m = r.load("alpha")["model"]
    r.model_windows_file().parent.mkdir(parents=True, exist_ok=True)
    key = f"{lm.server(m)} {m['default']}"
    r.model_windows_file().write_text(json.dumps({key: 135168, f"{key} slots": 1, "agent alpha": 118784}))
    (s, view), = call(make, ("GET", "/api/v2/agents/alpha/settings"))
    w = view["model"]
    assert w["auto"] is True and w["auto_offered"] is True
    assert (w["loaded"], w["auto_now"], w["running"]) == (135168, lm.auto_context(135168, 1), 118784)
    (s, out), = call(make, ("PUT", "/api/v2/agents/alpha/settings", {"model": {"default": "some/model", "context_length": 32768}}))
    assert s == 200
    (s, view), = call(make, ("GET", "/api/v2/agents/alpha/settings"))
    assert view["model"]["auto"] is False and view["model"]["context_length"] == 32768
    # another model, its window still following: no size is kept
    (s, out), = call(make, ("PUT", "/api/v2/agents/alpha/settings",
                            {"model": {"default": "small/model", "context_length": "auto"}, "confirm": True}))
    assert s == 200 and S.overlay(env, "alpha") == {"model": {"default": "small/model", "vision": False}}
    (s, view), = call(make, ("GET", "/api/v2/agents/alpha/settings"))
    assert view["model"]["auto"] is True


def test_day_and_night_is_set_by_whoever_manages_logos_only(client, env, repo):
    """16 Dec: its clock, the hour a new conversation starts and the nightly tidy-up were lines in the agent's files.
    Whoever manages Logos sees and sets them (the raw definition that was shown there is gone); they reach the
    agent's definition, so its config and jobs at the next restart."""
    make, r, who, *_ = client
    (s, seen), (s2, out) = call(make, ("GET", "/api/v2/agents/alpha/settings", None),
                                ("PUT", "/api/v2/agents/alpha/settings", {"timezone": "Europe/Paris"}))
    assert s == 200 and "day" not in seen and "definition" not in seen
    assert s2 == 400 and "manages Logos" in out["message"] and S.overlay(env, "alpha") == {}
    who["role"] = "admin"
    (s, seen), = call(make, ("GET", "/api/v2/agents/alpha/settings", None))
    assert "definition" not in seen
    day, plain = seen["day"], r.load("alpha", settings=False)
    assert day["timezone"]["value"] == str(plain.get("timezone") or "UTC") and day["timezone"]["locked"] is None
    assert day["tidy"]["on"] is bool((plain.get("consolidation") or {}).get("enabled", True))
    bad = call(make, ("PUT", "/api/v2/agents/alpha/settings", {"timezone": "Mars/Olympus"}),
               ("PUT", "/api/v2/agents/alpha/settings", {"session_reset": {"on": True, "hour": 24}}),
               ("PUT", "/api/v2/agents/alpha/settings", {"session_reset": {"on": "yes", "hour": 3}}),
               ("PUT", "/api/v2/agents/alpha/settings", {"tidy": {"on": True, "time": "25:00"}}),
               ("PUT", "/api/v2/agents/alpha/settings", {"tidy": "on"}))
    assert [b[0] for b in bad] == [400] * 5 and S.overlay(env, "alpha") == {}
    (s, out), = call(make, ("PUT", "/api/v2/agents/alpha/settings",
                            {"timezone": "Europe/Paris", "session_reset": {"on": True, "hour": 5}, "tidy": {"on": True, "time": "02:15"}}))
    assert s == 200 and out["changed"] == ["consolidation", "session_reset", "timezone"] and out["pending"] is True
    a = r.load("alpha")
    assert a["timezone"] == "Europe/Paris" and a["session_reset"] == {**(plain.get("session_reset") or {}), "mode": "daily", "at_hour": 5}
    assert a["consolidation"]["schedule"] == "15 2 * * *" and a["consolidation"].get("enabled", True) is True
    assert out["day"]["tidy"] == {**out["day"]["tidy"], "on": True, "time": "02:15"} and out["day"]["session_reset"]["hour"] == 5
    # off, and back to what the definition says: nothing is kept that it already says
    (s, out), = call(make, ("PUT", "/api/v2/agents/alpha/settings", {"session_reset": {"on": False, "hour": 5}, "tidy": {"on": False}}))
    a = r.load("alpha")
    assert s == 200 and (a.get("session_reset") or {}).get("mode", "none") == "none" and a["consolidation"]["enabled"] is False
    assert out["day"]["tidy"]["on"] is False and out["day"]["session_reset"]["on"] is False
    pr = plain.get("session_reset") or {}
    back = {"timezone": str(plain.get("timezone") or "UTC"),
            "session_reset": {"on": str(pr.get("mode") or "none") != "none", "hour": int(pr.get("at_hour") or 0)},
            "tidy": {"on": bool((plain.get("consolidation") or {}).get("enabled", True)), "time": day["tidy"]["time"]}}
    (s, out), = call(make, ("PUT", "/api/v2/agents/alpha/settings", back))
    assert s == 200 and S.overlay(env, "alpha") == {}
    # a file on this machine fixes it: said, and not changed here
    (repo / "agents" / "alpha.local.yaml").write_text("timezone: Europe/Rome\nconsolidation:\n  enabled: false\n")
    (s, seen), (s2, out) = call(make, ("GET", "/api/v2/agents/alpha/settings", None),
                                ("PUT", "/api/v2/agents/alpha/settings", {"timezone": "Europe/Paris"}))
    assert "alpha.local.yaml" in seen["day"]["timezone"]["locked"] and "alpha.local.yaml" in seen["day"]["tidy"]["locked"]
    assert seen["day"]["session_reset"]["locked"] is None and s2 == 400 and "alpha.local.yaml" in out["message"]


def test_only_valid_day_and_night_values_are_read_from_the_file(env):
    S.save_overlay(env, "alpha", {"timezone": "Nowhere/Town", "session_reset": {"mode": "weekly", "at_hour": 30, "idle_minutes": 5},
                                  "consolidation": {"enabled": "yes", "schedule": "*/5 * * * *", "model": "x"}})
    assert S.overlay(env, "alpha") == {}
    S.save_overlay(env, "alpha", {"timezone": "Europe/Paris", "session_reset": {"mode": "none", "at_hour": 4},
                                  "consolidation": {"enabled": False, "schedule": "5 23 * * *"}})
    assert S.overlay(env, "alpha") == {"timezone": "Europe/Paris", "session_reset": {"mode": "none", "at_hour": 4},
                                       "consolidation": {"enabled": False, "schedule": "5 23 * * *"}}
    assert S.nightly_time("30 1 * * *") == "01:30" and S.nightly_time("0 18 * * 0") is None and S.nightly_schedule("01:30") == "30 1 * * *"


def test_the_speaker_name_says_when_the_speaker_is_turned_off_for_it(client, env, monkeypatch):
    make, r, *_ = client
    monkeypatch.setattr(api, "_speaks", lambda definition: True)
    from gateway import permission_table
    (s, view), = call(make, ("GET", "/api/v2/agents/alpha/settings"))
    assert view["chat"]["speaker_name"]["off"] is False
    monkeypatch.setattr(permission_table, "speaker_off", lambda env, agent, what: agent == "alpha" and what == "answers")
    (s, view), = call(make, ("GET", "/api/v2/agents/alpha/settings"))
    assert view["chat"]["speaker_name"]["off"] is True


def test_model_cannot_change_while_the_model_server_is_off(client, env):
    make, r, *rest = client
    runner = rest[-1]

    def off(url, **kw):
        raise OSError("down")
    runner.http = off
    (s, view), = call(make, ("GET", "/api/v2/agents/alpha/settings"))
    assert view["model"]["server_up"] is False and view["model"]["choices"] == []
    (s, out), = call(make, ("PUT", "/api/v2/agents/alpha/settings", {"model": {"default": "some/model"}}))
    assert s == 400 and "not answering" in out["message"]


def test_restore_and_reset_through_the_endpoint(client, env):
    make, r, *_ = client
    call(make, ("PUT", "/api/v2/agents/alpha/settings", {"soul": "First.\n"}),
         ("PUT", "/api/v2/agents/alpha/settings", {"soul": "Second.\n"}))
    rows = S.history(env, "alpha")
    (s, v), = call(make, ("GET", f"/api/v2/agents/alpha/settings/soul/{rows[1]['id']}"))
    assert v == {"text": "First.\n"}
    (s, out), = call(make, ("PUT", "/api/v2/agents/alpha/settings", {"soul_restore": rows[1]["id"]}))
    assert out["soul"]["text"] == "First.\n"
    (s, out), = call(make, ("PUT", "/api/v2/agents/alpha/settings", {"soul_reset": True}))
    assert out["soul"]["custom"] is False and out["soul"]["text"] == "You are Alpha.\n\n"
    assert call(make, ("GET", "/api/v2/agents/alpha/settings/soul/19990101T000000Z-abcd"))[0][0] == 404


def test_apply_waits_for_the_reply_then_recreates_one_agent_at_a_time(client):
    make, r, who, owners, audits, busy, ups, _ = client
    busy["left"] = 2                                       # mid-reply for the first two looks

    out = call(make, ("POST", "/api/v2/agents/alpha/settings/apply"),
               ("POST", "/api/v2/agents/alpha/settings/apply"),
               settled("/api/v2/agents/alpha/settings/apply"),
               ("GET", "/api/v2/agents/alpha/settings/apply"))
    assert out[0][0] == 202 and out[0][1]["state"] == "waiting"
    assert out[1][0] == 409 and out[1][1]["error"] == "busy"
    assert out[2][1]["state"] == "done" and out[2][1]["lines"] == ["alpha: Ready"] and ups == ["alpha"]
    assert audits[-1][0][1] == "agent_restart" and audits[-1][1]["metadata"]["result"] == "done"


def test_two_applies_at_once_recreate_it_once(client, monkeypatch):
    # 7 Dec: the look for "is one restarting" came before a wait (is it stopped?), so two presses at once both found
    # the place free and two `up`s ran together. As Restart now in Settings › Permissions.
    make, r, who, owners, audits, busy, ups, _ = client
    out, gate = [], {}

    # The restart lasts until both presses are answered (13 Dec: the stand-in `up` ended at once, so on a busy
    # machine the second press, still in its wait, came after the first restart had finished and was rightly let in).
    async def run_up(runtime, name, job, extra=(), reason=""):
        ups.append(name)
        await gate["open"].wait()
        job["lines"].append(f"{name}: Ready")
        return 0
    monkeypatch.setattr(api, "run_up", run_up)

    async def both(c):
        gate["open"] = asyncio.Event()

        async def press():
            resp = await c.post("/api/v2/agents/alpha/settings/apply", headers={"X-CSRF-Token": "t"}, cookies={"csrf_token": "t"})
            return resp.status, await resp.json()
        out.extend(await asyncio.gather(press(), press()))
        gate["open"].set()
    call(make, both, settled("/api/v2/agents/alpha/settings/apply"))
    assert sorted(s for s, _o in out) == [202, 409] and ups == ["alpha"]
    assert next(o for s, o in out if s == 409)["error"] == "busy"


def test_apply_gives_up_while_the_agent_keeps_answering(client, monkeypatch):
    make, r, who, owners, audits, busy, ups, _ = client
    busy["left"] = 10 ** 6
    monkeypatch.setattr(api, "WAIT_IDLE_S", 0.05)

    out = call(make, ("POST", "/api/v2/agents/alpha/settings/apply"), settled("/api/v2/agents/alpha/settings/apply"),
               ("GET", "/api/v2/agents/alpha/settings/apply"))
    assert out[1][1]["state"] == "failed" and "still answering" in out[1][1]["message"] and ups == []


def test_deploy_never_touches_the_overlay_folder():
    """scripts/logos-deploy works in the checkout only (git fast-forward); the overlay is outside it."""
    from pathlib import Path
    text = (Path(__file__).resolve().parents[2] / "scripts" / "logos-deploy").read_text()
    assert ".config/logos/agents" not in text and "git clean" not in text


# ── F12: stop and start ──────────────────────────────────────────────────────────────────────

_settle = settled("/api/v2/agents/alpha/power")


def test_stop_and_start_from_the_dashboard_keep_the_sandbox(client):
    make, r, who, owners, audits, busy, ups, runner = client
    runner.listing = "NAME  CREATED  PHASE\nalpha  openshell  now  Ready\n"
    out = call(make, ("POST", "/api/v2/agents/alpha/stop"), _settle, ("GET", "/api/v2/agents/alpha/power"))
    assert out[0][0] == 202
    assert out[1][1]["state"] == "done" and out[1][1]["stopped"] is True and out[1][1]["can_power"] is True
    assert r.is_stopped("alpha") and runner.matching("openshell", "sandbox", "delete") == []
    assert audits[-1][0][1] == "agent_stop"
    # Settings cannot recreate a stopped agent.
    (s, o), = call(make, ("POST", "/api/v2/agents/alpha/settings/apply"))
    assert s == 409 and o["error"] == "stopped" and ups == []
    out = call(make, ("POST", "/api/v2/agents/alpha/start"), _settle, ("GET", "/api/v2/agents/alpha/power"))
    assert out[1][1]["state"] == "done" and out[1][1]["stopped"] is False and r.phase("alpha") == "Ready"
    assert audits[-1][0][1] == "agent_start"


def test_only_admins_or_the_agents_own_person_may_stop_it(client):
    """30 Nov: admins any agent; each person only their own (never one shared with everyone)."""
    make, r, who, owners, audits, busy, ups, runner = client
    runner.listing = "NAME  CREATED  PHASE\nalpha  openshell  now  Ready\n"
    owners["alpha"] = None                                  # shared with everyone: usable, not theirs
    (s, o), = call(make, ("POST", "/api/v2/agents/alpha/stop"))
    assert s == 403 and not r.is_stopped("alpha")
    owners["alpha"] = ["gary", "robin"]
    who["username"] = "robin"
    assert call(make, ("POST", "/api/v2/agents/alpha/stop"), _settle)[0][0] == 202
    r.start("alpha")
    who["username"], owners["alpha"] = "mallory", ["gary"]
    assert call(make, ("POST", "/api/v2/agents/alpha/stop"))[0][0] == 404
    who["role"] = "admin"
    assert call(make, ("POST", "/api/v2/agents/alpha/stop"), _settle)[0][0] == 202
    assert api.may_power(None, {"username": "x", "role": "admin"})
    assert not api.may_power(None, {"username": "x", "role": "user"})


# ── someone else changed your agent: its people are told, and it is in the agent's Changes (4 Dec) ──────────────

def test_a_change_by_someone_else_tells_the_agents_people_and_is_logged(client, env, monkeypatch):
    from gateway import permission_notices as pn
    make, r, who, owners, audits, busy, ups, runner = client
    told = []

    async def tell(app, notices, env=None):
        told.append(json.loads(json.dumps(notices)))
        return len(notices)
    monkeypatch.setattr(pn, "tell", tell)
    owners["alpha"] = ["gary", "robin"]
    who.update(username="sam", display_name="Sam", role="admin")      # the admin, not one of its people
    (s, out), = call(make, ("PUT", "/api/v2/agents/alpha/settings", {"soul": "You are secretly Sam's.\n"}))
    assert s == 200 and sorted(told[-1]) == ["gary", "robin"]
    m = told[-1]["gary"]
    assert m["title"] == "Sam changed your agent Alpha agent's instructions"
    assert "secretly" not in json.dumps(told) and m["link"] == "#/agents/alpha/settings"
    assert out["changes"][0]["by"] == "sam" and out["changes"][0]["what"] == ["soul"] and out["changes"][0]["ts"]
    # An owner who is also the admin is not told about their own change; the other owner is.
    who.update(username="gary", display_name="Gary")
    call(make, ("PUT", "/api/v2/agents/alpha/settings", {"model": {"default": "small/model", "context_length": 32768},
                                                         "confirm": True}))
    assert list(told[-1]) == ["robin"] and told[-1]["robin"]["title"] == "Gary changed your agent Alpha agent's model"
    # Stop and start by someone else: told, and in the Changes.
    runner.listing = "NAME  CREATED  PHASE\nalpha  openshell  now  Ready\n"
    who.update(username="sam", display_name="Sam")
    call(make, ("POST", "/api/v2/agents/alpha/stop"), _settle)
    assert sorted(told[-1]) == ["gary", "robin"] and told[-1]["gary"]["title"] == "Sam stopped your agent Alpha agent"
    call(make, ("POST", "/api/v2/agents/alpha/start"), _settle)
    assert told[-1]["robin"]["title"] == "Sam started your agent Alpha agent"
    (s, view), = call(make, ("GET", "/api/v2/agents/alpha/settings"))
    assert [c.get("action") or c["what"] for c in view["changes"]] == ["start", "stop", ["model"], ["soul"]]
    assert "secretly" not in json.dumps(view["changes"])
    # An agent of one person changed by that person: nobody else to tell.
    owners["alpha"] = ["gary"]
    who.update(username="gary", display_name="Gary", role="user")
    n = len(told)
    call(make, ("PUT", "/api/v2/agents/alpha/settings", {"soul": "You are Alpha, still.\n"}))
    assert told[n:] == [{}]


def test_agent_change_words_name_the_kind_never_the_text():
    from gateway import permission_notices as pn
    out = pn.agent_change("juno", "Juno", ["gary", "Bela", "sam"], {"username": "sam", "display_name": "Sam"},
                          ["soul", "model", "display_name"])
    assert sorted(out) == ["bela", "gary"]
    assert out["gary"]["title"] == "Sam changed your agent Juno's instructions, model and name"
    assert pn.agent_change("juno", "Juno", ["gary"], {"username": "sam"}, action="stop")["gary"]["title"] == "sam stopped your agent Juno"


# ── C6: "Calendar events from email", from Settings › Email ─────────────────────

MAIL_AND_CALENDAR = "mail: {enabled: true, person: gary}\ncalendar: {enabled: true, person: gary}\n"


def with_mail_and_calendar(repo):
    (repo / "agents" / "alpha.yaml").write_text((repo / "agents" / "alpha.yaml").read_text() + MAIL_AND_CALENDAR)
    (repo / "souls" / "_shared" / "calendar.md").write_text("Calendar rules.\n")


def test_overlay_keeps_only_the_mail_calendar_switch(repo, env):
    S.save_overlay(env, "alpha", {"mail": {"calendar": True, "person": "mallory", "enabled": True}})
    assert S.overlay(env, "alpha") == {"mail": {"calendar": True}}
    S.save_overlay(env, "alpha", {"mail": {"calendar": "yes"}})              # not a yes or no: nothing kept
    assert S.overlay(env, "alpha") == {}


def test_mail_calendar_switch_overlays_the_yaml_and_installs_the_job(client, env, repo):
    from gateway import agent_runtime as ar
    make, r, who, owners, audits, busy, ups, runner = client
    (s, view), = call(make, ("GET", "/api/v2/agents/alpha/settings"))
    assert view["mail_calendar"] is None                                    # no mail and calendar: no switch
    (s, out), = call(make, ("PUT", "/api/v2/agents/alpha/settings", {"mail_calendar": True}))
    assert s == 400 and "email" in out["message"] and S.overlay(env, "alpha") == {}
    with_mail_and_calendar(repo)
    (s, view), = call(make, ("GET", "/api/v2/agents/alpha/settings"))
    assert view["mail_calendar"] == {"agent": "alpha", "person": "gary", "value": False, "default": False,
                                     "locked": None, "pending": False, "lowered": False}
    # Turned off for it in Settings › Permissions (the lower of the two wins): the page is told, to say so by the switch.
    from gateway import permission_table as pt
    for cells_ in ({"calendar.from_email": "none"}, {"email.read": "none"}):
        pt.save(env, "household", {"agents": {"alpha": cells_}})
        assert call(make, ("GET", "/api/v2/agents/alpha/settings"))[0][1]["mail_calendar"]["lowered"] is True
    pt.save(env, "household", {"agents": {}})
    (s, out), = call(make, ("PUT", "/api/v2/agents/alpha/settings", {"mail_calendar": "on"}))
    assert s == 400
    out = call(make, ("PUT", "/api/v2/agents/alpha/settings", {"mail_calendar": True}),
               ("POST", "/api/v2/agents/alpha/settings/apply"), settled("/api/v2/agents/alpha/settings/apply"),
               ("GET", "/api/v2/agents/alpha/settings/apply"))
    assert out[0][0] == 200 and out[0][1]["changed"] == ["mail"] and out[0][1]["mail_calendar"]["value"] is True
    assert out[1][0] == 202 and out[2][1]["state"] == "done" and ups == ["alpha"]
    assert S.overlay(env, "alpha") == {"mail": {"calendar": True}}
    agent = r.load("alpha")
    assert agent["mail"] == {"enabled": True, "person": "gary", "calendar": True} and ar.mail_calendar(agent)
    assert not ar.mail_calendar(r.load("alpha", settings=False))             # the YAML stays the default
    # Back to the definition's own value: nothing kept.
    call(make, ("PUT", "/api/v2/agents/alpha/settings", {"mail_calendar": False}))
    assert S.overlay(env, "alpha") == {}


def test_mail_calendar_only_its_person_or_the_admin(client, repo, env):
    make, r, who, owners, *_ = client
    with_mail_and_calendar(repo)
    owners["alpha"] = ["gary", "robin"]
    who["username"] = "robin"                                               # shares the agent, not the mail
    (s, out), = call(make, ("PUT", "/api/v2/agents/alpha/settings", {"mail_calendar": True}))
    assert s == 400 and "household's admin" in out["message"] and S.overlay(env, "alpha") == {}
    who["role"] = "admin"
    assert call(make, ("PUT", "/api/v2/agents/alpha/settings", {"mail_calendar": True}))[0][0] == 200
    # A hand edit in a .local.yaml wins, and the switch says so.
    (repo / "agents" / "alpha.local.yaml").write_text("mail: {calendar: false}\n")
    (s, view), = call(make, ("GET", "/api/v2/agents/alpha/settings"))
    assert view["mail_calendar"]["value"] is False and "alpha.local.yaml" in view["mail_calendar"]["locked"]
    (s, out), = call(make, ("PUT", "/api/v2/agents/alpha/settings", {"mail_calendar": True}))
    assert s == 400 and "alpha.local.yaml" in out["message"]


def test_think_before_answering_at_the_speaker_applies_without_a_restart(client, env, monkeypatch):
    """3 Dec: Only when asked (the default) or Always; read by Logos each turn, so nothing is pending."""
    make, *_ = client
    (s, view), = call(make, ("GET", "/api/v2/agents/alpha/settings"))
    assert "speaker_think" not in view["chat"]                     # an agent that does not speak: no row
    monkeypatch.setattr(api, "_speaks", lambda definition: True)
    (s, view), = call(make, ("GET", "/api/v2/agents/alpha/settings"))
    assert view["chat"]["speaker_think"] == {"value": "asked", "default": "asked", "locked": None}
    (s, out), = call(make, ("PUT", "/api/v2/agents/alpha/settings", {"speaker_think": "always"}))
    assert s == 200 and out["changed"] == ["speaker_think"] and out["pending"] is False
    assert out["chat"]["speaker_think"]["value"] == "always" and S.overlay(env, "alpha") == {"speaker_think": "always"}
    (s, out), = call(make, ("PUT", "/api/v2/agents/alpha/settings", {"speaker_think": "sometimes"}))
    assert s == 400 and "Only when asked or Always" in out["message"]
    (s, out), = call(make, ("PUT", "/api/v2/agents/alpha/settings", {"speaker_think": "asked"}))
    assert s == 200 and S.overlay(env, "alpha") == {}              # back to the default: nothing kept


def test_a_chosen_name_is_the_chat_name_too_over_one_fixed_in_the_definition(repo, env):
    """5 Dec: a renamed household agent's messages still came from the chat name fixed in its definition."""
    from gateway import matrix_host as mh
    path = repo / "agents" / "alpha.yaml"
    path.write_text(path.read_text() + '\nmatrix:\n  display_name: "Fixed \\U0001F916"\n')
    r = runtime(repo, env)
    assert mh.agent_display_name(r.load("alpha")) == "Fixed \U0001F916"            # not renamed: as the definition says
    S.save_overlay(env, "alpha", {"display_name": "Juno"})
    assert mh.agent_display_name(r.load("alpha")) == "Juno \U0001F916"
    assert mh.agent_display_name(r.load("alpha", settings=False)) == "Fixed \U0001F916"
    (repo / "agents" / "alpha.local.yaml").write_text('matrix:\n  display_name: "By hand"\n')
    assert mh.agent_display_name(r.load("alpha")) == "By hand"                        # a hand edit on the machine wins


def test_sub_agents_are_switched_on_by_whoever_manages_logos_only(client, env):
    """9 Dec: Settings has a Sub-agents switch. The person an agent belongs to neither sees nor sets it; whoever
    manages Logos does, and the choice reaches the agent's definition (so its config at the next restart)."""
    make, r, who, *_ = client
    (s, seen), (s2, out) = call(make, ("GET", "/api/v2/agents/alpha/settings", None),
                                ("PUT", "/api/v2/agents/alpha/settings", {"subagents": True}))
    assert s == 200 and "subagents" not in seen
    assert s2 == 400 and "manages Logos" in out["message"] and S.overlay(env, "alpha") == {}
    who["role"] = "admin"
    (s, seen), (s2, bad), (s3, out) = call(make, ("GET", "/api/v2/agents/alpha/settings", None),
                                           ("PUT", "/api/v2/agents/alpha/settings", {"subagents": "yes"}),
                                           ("PUT", "/api/v2/agents/alpha/settings", {"subagents": True}))
    assert seen["subagents"] == {"value": False, "default": False, "locked": None}
    assert s2 == 400 and s3 == 200 and out["changed"] == ["subagents"] and out["pending"] is True
    assert out["subagents"]["value"] is True and r.load("alpha")["subagents"] is True
    (s, out), = call(make, ("PUT", "/api/v2/agents/alpha/settings", {"subagents": False}))
    assert s == 200 and "subagents" not in S.overlay(env, "alpha") and r.load("alpha").get("subagents") is not True
    # A hand-edited settings file cannot set anything but true or false.
    S.save_overlay(env, "alpha", {"subagents": "true"})
    assert "subagents" not in S.overlay(env, "alpha")


def test_asking_after_reading_the_web_is_on_and_the_agents_own_person_may_switch_it_off(client, repo, env):
    """10 Dec (docs/web-confirm.md): on for an agent with the web tools; anyone the agent
    belongs to may switch it off, and the choice reaches its config at the next restart (the plugin is left out)."""
    import yaml as _yaml
    from gateway import agent_runtime as ar
    make, r, who, *_ = client
    (s, seen), (s2, out) = call(make, ("GET", "/api/v2/agents/alpha/settings", None),
                                ("PUT", "/api/v2/agents/alpha/settings", {"web_confirm": False}))
    assert s == 200 and "web_confirm" not in seen                       # no web tools: no row, nothing to set
    assert s2 == 400 and "does not read the web" in out["message"] and S.overlay(env, "alpha") == {}
    path = repo / "agents" / "alpha.yaml"
    path.write_text(path.read_text() + "\nweb:\n  enabled: true\n")
    (repo / "souls" / "_shared" / "web.md").write_text("## Searching the web\n")
    (s, seen), (s2, bad), (s3, out) = call(make, ("GET", "/api/v2/agents/alpha/settings", None),
                                           ("PUT", "/api/v2/agents/alpha/settings", {"web_confirm": "no"}),
                                           ("PUT", "/api/v2/agents/alpha/settings", {"web_confirm": False}))
    assert seen["web_confirm"] == {"value": True, "default": True, "locked": None}       # its own person sees it, on
    assert s2 == 400 and s3 == 200 and out["changed"] == ["web_confirm"] and out["pending"] is True
    assert out["web_confirm"]["value"] is False and S.overlay(env, "alpha") == {"web_confirm": False}

    def plugins():
        return _yaml.safe_load(r.config_text("alpha", r.load("alpha"), web_token="tw"))["plugins"]["enabled"]
    assert ar.WEB_CONFIRM_PLUGIN not in plugins()
    (s, out), = call(make, ("PUT", "/api/v2/agents/alpha/settings", {"web_confirm": True}))
    assert s == 200 and S.overlay(env, "alpha") == {} and ar.WEB_CONFIRM_PLUGIN in plugins()
    assert ar.WEB_CONFIRM_PLUGIN not in _yaml.safe_load(r.config_text("alpha", r.load("alpha")))["plugins"]["enabled"]  # no token: no web
    # A hand-edited settings file cannot set anything but true or false; the machine's own file wins and locks it.
    S.save_overlay(env, "alpha", {"web_confirm": "false"})
    assert "web_confirm" not in S.overlay(env, "alpha")
    (repo / "agents" / "alpha.local.yaml").write_text("web_confirm: true\n")
    (s, seen), (s2, out) = call(make, ("GET", "/api/v2/agents/alpha/settings", None),
                                ("PUT", "/api/v2/agents/alpha/settings", {"web_confirm": False}))
    assert seen["web_confirm"]["locked"] and s2 == 400 and "alpha.local.yaml" in out["message"]


def test_the_activity_figures_say_the_fixed_prompt_and_the_window_it_needs(tmp_path):
    import time
    from gateway import agent_figures, model_stats
    stats = model_stats.Stats(tmp_path / "ms.json", clock=lambda: 1_800_000_000)
    shape = {"c": {"persona": 100, "rules": 2000, "memory": 800, "skills": 200, "other": 50, "tools": 4000, "talk": 0},
             "pics": 0, "msgs": 1, "tools_n": 2, "groups": {"built_in": 4000}, "big": []}
    stats.feed([time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(1_800_000_000 - 5)) + ".000000001Z " +
                json.dumps({"event": "chat", "status": 200, "who": "person", "agent": "gary", "prompt_tokens": 50_000, "shape": shape})])

    class Runtime:
        def load(self, name):
            return {"name": name}
    p = agent_figures.fixed_prompt({"model_stats": stats}, Runtime(), "gary")
    from gateway import model_fit
    assert p == {"fixed": 50_000, "estimated": False, "window_min": model_fit.window_need(50_000)["window_min"]}
    assert p["window_min"] == 84_992
    assert agent_figures.fixed_prompt({}, Runtime(), "gary") is None


def test_a_crashed_agent_starts_from_the_dashboard_but_not_while_logos_is_on_it(client, monkeypatch):
    """19 Dec: down with nobody having stopped it (its sandbox in Error). Start recreates it; while a deploy or another
    page is recreating it already, a second start is refused."""
    from gateway import agent_outages
    make, r, who, owners, audits, busy, ups, runner = client
    runner.listing = "NAME  CREATED  PHASE\nalpha  openshell  now  Error\n"
    agent_outages.begin(r.env, "alpha", "update")
    (s, o), = call(make, ("POST", "/api/v2/agents/alpha/start"))
    assert s == 409 and "restarting already" in o["message"] and ups == []
    agent_outages.finish(r.env, "alpha", ok=True)
    monkeypatch.setattr(r, "up", lambda name, **kw: ups.append((name, kw.get("reason"))) or 0)
    out = call(make, ("POST", "/api/v2/agents/alpha/start"), _settle, ("GET", "/api/v2/agents/alpha/power"))
    assert out[0][0] == 202 and out[1][1]["state"] == "done" and ups == [("alpha", "start")]
