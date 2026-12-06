"""The model PC's settings kept in Logos: what is accepted, what the watcher is told, who may ask."""
import asyncio
import re
import stat
from pathlib import Path

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import dashboard_api, model_pc
from gateway.auth import middleware

REPO = Path(__file__).resolve().parents[2]
GGUF = r"C:\models\qwen\Model-Q4_K_M.gguf"


def test_a_model_gets_the_defaults_and_keeps_what_was_set():
    m = model_pc.clean({"id": "qwen/a", "model": GGUF, "n_cpu_moe": "25", "thinking": "low"})
    assert m == {"id": "qwen/a", "model": GGUF, "mmproj": "", "window": 135168, "parallel": 1, "gpu_layers": 99,
                 "n_cpu_moe": 25, "kv_cache": "q8_0", "thinking": "low"}
    assert model_pc.clean({"id": "a", "model": GGUF})["n_cpu_moe"] is None       # a dense model: no experts flag


@pytest.mark.parametrize("entry", [
    {"id": "a", "model": r"C:\llama\llama-server.exe"},                 # only .gguf files
    {"id": "a", "model": 'C:\\m\\a.gguf" --flag "x.gguf'},              # a quote would end the path on the command line
    {"id": "a", "model": "C:\\m\\a.gguf\n  evil: 1\n  b.gguf"},         # a new line would add to the YAML
    {"id": "a", "model": r"C:\m\%TEMP%\a.gguf"},
    {"id": "a b", "model": GGUF}, {"id": 'a"', "model": GGUF}, {"id": "", "model": GGUF},
    {"id": "a", "model": GGUF, "mmproj": "x.bin"},
    {"id": "a", "model": GGUF, "window": 1}, {"id": "a", "model": GGUF, "window": "lots"},
    {"id": "a", "model": GGUF, "parallel": 99}, {"id": "a", "model": GGUF, "n_cpu_moe": -1},
    {"id": "a", "model": GGUF, "thinking": "max"}, {"id": "a", "model": GGUF, "kv_cache": "q2"},
    {"id": "a", "model": GGUF, "window": True},
])
def test_what_could_reach_past_a_setting_is_refused(entry):
    with pytest.raises(ValueError):
        model_pc.clean(entry)


def test_the_list_is_kept_owner_only_and_an_id_is_there_once(tmp_path):
    f = tmp_path / "model-pc.json"
    model_pc.put_model({"id": "a", "model": GGUF}, f)
    model_pc.put_model({"id": "b", "model": GGUF, "thinking": "off"}, f)
    model_pc.put_model({"id": "a", "model": GGUF, "window": 4096}, f)             # the same id: replaced
    assert [(m["id"], m["window"]) for m in model_pc.load(f)["models"]] == [("b", 135168), ("a", 4096)]
    assert stat.S_IMODE(f.stat().st_mode) == 0o600
    model_pc.remove_model("b", f)
    assert [m["id"] for m in model_pc.load(f)["models"]] == ["a"]
    with pytest.raises(ValueError):
        model_pc.set_models([{"id": "a", "model": GGUF}, {"id": "a", "model": GGUF}], f)


def test_the_revision_changes_with_the_settings_only(tmp_path):
    f = tmp_path / "model-pc.json"
    model_pc.put_model({"id": "a", "model": GGUF}, f)
    first = model_pc.revision(model_pc.load(f))
    model_pc.ask_restart(f); model_pc.new_token(f)
    assert model_pc.revision(model_pc.load(f)) == first
    model_pc.put_model({"id": "a", "model": GGUF, "thinking": "low"}, f)
    assert model_pc.revision(model_pc.load(f)) != first


def test_the_token_is_kept_as_a_hash_and_a_new_one_ends_the_old(tmp_path):
    f = tmp_path / "model-pc.json"
    assert not model_pc.token_ok(model_pc.load(f), "Bearer anything")              # not linked: nothing passes
    one = model_pc.new_token(f)
    assert one not in f.read_text()
    assert model_pc.token_ok(model_pc.load(f), f"Bearer {one}") and not model_pc.token_ok(model_pc.load(f), "Bearer no")
    two = model_pc.new_token(f)
    assert not model_pc.token_ok(model_pc.load(f), f"Bearer {one}") and model_pc.token_ok(model_pc.load(f), f"Bearer {two}")
    model_pc.unlink(f)
    assert not model_pc.token_ok(model_pc.load(f), f"Bearer {two}") and not model_pc.view(f)["linked"]


def test_the_view_says_when_the_pc_has_applied_the_settings(tmp_path):
    f = tmp_path / "model-pc.json"
    model_pc.new_token(f)
    model_pc.put_model({"id": "a", "model": GGUF}, f)
    assert model_pc.view(f)["applied"] is False and model_pc.view(f)["heard"] is False
    want = model_pc.sync({"applied": "", "restart": 0, "running": True, "watcher": "2",
                          "files": [{"path": GGUF, "size": 5}, {"path": 'bad"path.gguf', "size": 1}, "junk"]}, f)
    assert [m["id"] for m in want["models"]] == ["a"] and want["restart"] == 0
    v = model_pc.view(f)
    assert v["heard"] and not v["applied"] and v["running"] and v["files"] == [{"path": GGUF, "size": 5}]
    model_pc.sync({"applied": want["revision"], "restart": 0}, f)
    assert model_pc.view(f)["applied"] is True
    model_pc.ask_restart(f)                                                         # asked: not applied until the PC says so
    assert model_pc.view(f)["applied"] is False and model_pc.sync({"applied": want["revision"], "restart": 0}, f)["restart"] == 1
    model_pc.sync({"applied": want["revision"], "restart": 1}, f)
    v = model_pc.view(f)
    assert v["applied"] is True and "hash" not in v and "token" not in v
    assert model_pc.view(f, now=v["seen_at"] + model_pc.QUIET_AFTER + 1)["heard"] is False
    assert "seen" not in model_pc.load(f)                                           # the PC's calls never write the settings file


def _app(tmp_path, monkeypatch, role):
    class Db:
        def get_user_by_id(self, uid):
            return {"username": uid}
    monkeypatch.setattr(dashboard_api, "auth_db", Db())

    @web.middleware
    async def as_user(request, handler):
        if request.path != model_pc.SYNC_PATH:
            request["current_user"] = {"sub": "gary", "role": role["v"]}
        return await handler(request)
    app = web.Application(middlewares=[as_user])
    model_pc.register(app, tmp_path / "model-pc.json")
    return app


def test_the_api_admin_sets_the_watcher_reads_nobody_else(tmp_path, monkeypatch):
    role = {"v": "admin"}

    async def flow():
        async with TestClient(TestServer(_app(tmp_path, monkeypatch, role))) as c:
            c.session.cookie_jar.update_cookies({"csrf_token": "t"})
            h = {"X-CSRF-Token": "t"}
            assert (await c.post(model_pc.SYNC_PATH, json={})).status == 404                       # not linked
            r = await (await c.post("/api/v2/models/pc/link", headers=h)).json()
            token = r["token"]
            assert (await c.post(model_pc.SYNC_PATH, json={}, headers={"Authorization": "Bearer wrong"})).status == 404
            r = await c.put("/api/v2/models/pc", json={"models": [{"id": "a", "model": "a.exe"}]}, headers=h)
            assert r.status == 400 and ".gguf" in (await r.json())["error"]
            r = await c.put("/api/v2/models/pc", json={"models": [{"id": "a", "model": GGUF, "thinking": "low"}]}, headers=h)
            assert r.status == 200 and (await r.json())["models"][0]["thinking"] == "low"
            got = await (await c.post(model_pc.SYNC_PATH, json={"running": True}, headers={"Authorization": f"Bearer {token}"})).json()
            assert set(got) == {"models", "revision", "restart"} and got["models"][0]["model"] == GGUF
            assert (await (await c.post("/api/v2/models/pc/restart", headers=h)).json())["applied"] is False
            seen = await (await c.get("/api/v2/models/pc")).json()
            assert seen["heard"] and "token" not in seen and "hash" not in seen
            assert (await c.post("/api/v2/models/pc/format-disk", headers=h)).status == 404
            role["v"] = "user"
            assert (await c.get("/api/v2/models/pc")).status == 403
            assert (await c.put("/api/v2/models/pc", json={"models": []}, headers=h)).status == 403
            assert (await c.post("/api/v2/models/pc/restart", headers=h)).status == 403
    asyncio.run(flow())


def test_only_the_watchers_path_is_open_without_a_session():
    assert model_pc.SYNC_PATH in middleware._PUBLIC_PATHS
    assert not any(p.startswith("/api/v2/models/pc") for p in middleware._PUBLIC_PATHS)


def test_the_watcher_builds_the_command_itself_and_checks_what_it_is_sent():
    """The PowerShell side is not run here; these hold it to the rules the Logos side relies on."""
    ps = (REPO / "infra" / "gpu-pc" / "logos-gpu-watch.ps1").read_text()
    assert "Invoke-Expression" not in ps and "iex " not in ps
    assert "llama-server.exe" in ps and "Test-Path -LiteralPath $path -PathType Leaf" in ps
    for level in model_pc.THINKING:
        assert f"'{level}'" in ps
    for kv in model_pc.KV_CACHE:
        assert f"'{kv}'" in ps
    assert model_pc.SYNC_PATH in ps
    assert re.search(r"\$models\.Count -gt 0", ps)                                  # an empty list never rewrites config.yaml
    assert not re.search(r"192\.168\.|10\.\d+\.\d+\.\d+", ps)                        # public repo: no real address
