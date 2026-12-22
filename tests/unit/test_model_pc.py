"""The model PC's settings kept in Logos: what is accepted, what the watcher is told, who may ask."""
import asyncio
import hashlib
import json
import re
import shutil
import stat
import subprocess
from pathlib import Path

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import dashboard_api, model_pc
from gateway.auth import middleware

REPO = Path(__file__).resolve().parents[2]
GGUF = r"C:\models\qwen\Model-Q4_K_M.gguf"
ANSWER = {"models", "revision", "restart", "downloads", "watcher", "games", "not_games", "look", "need_hardware", "notify"}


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
            assert set(got) == ANSWER and got["models"][0]["model"] == GGUF
            assert set(got["watcher"]) == {"version", "sha256"}                    # a version and a hash, never script text
            served = await c.get("/api/v2/model-pc/watch.ps1")                     # what the PC fetches is what the hash names
            assert hashlib.sha256(await served.read()).hexdigest() == got["watcher"]["sha256"]
            assert (await (await c.post("/api/v2/models/pc/restart", headers=h)).json())["applied"] is False
            seen = await (await c.get("/api/v2/models/pc")).json()
            assert seen["heard"] and "token" not in seen and "hash" not in seen
            assert (await c.post("/api/v2/models/pc/format-disk", headers=h)).status == 404
            role["v"] = "user"
            assert (await c.get("/api/v2/models/pc")).status == 403
            assert (await c.put("/api/v2/models/pc", json={"models": []}, headers=h)).status == 403
            assert (await c.post("/api/v2/models/pc/restart", headers=h)).status == 403
    asyncio.run(flow())


def test_a_save_from_an_older_list_is_refused_and_keeps_what_was_added_since(tmp_path, monkeypatch):
    """7 Dec review: the page sends the whole list; one read before a download finished must not drop that model."""
    role = {"v": "admin"}

    async def flow():
        async with TestClient(TestServer(_app(tmp_path, monkeypatch, role))) as c:
            c.session.cookie_jar.update_cookies({"csrf_token": "t"})
            h = {"X-CSRF-Token": "t"}
            r = await (await c.put("/api/v2/models/pc", json={"models": [{"id": "a", "model": GGUF}]}, headers=h)).json()
            old = r["revision"]
            await asyncio.to_thread(model_pc.put_model, {"id": "b", "model": GGUF}, tmp_path / "model-pc.json")  # a download finished
            r = await c.put("/api/v2/models/pc", json={"models": [{"id": "a", "model": GGUF, "window": 4096}], "revision": old}, headers=h)
            out = await r.json()
            assert r.status == 409 and out["error"] and [m["id"] for m in out["models"]] == ["a", "b"]
            r = await c.put("/api/v2/models/pc", json={"models": [{"id": "a", "model": GGUF, "window": 4096}, out["models"][1]],
                                                       "revision": out["revision"]}, headers=h)
            assert r.status == 200 and [(m["id"], m["window"]) for m in (await r.json())["models"]] == [("a", 4096), ("b", 135168)]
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


def test_the_setup_line_fetches_the_script_from_this_logos_and_passes_the_address_and_token():
    token = "a" * 43
    line = model_pc.setup_line("http://192.0.2.10:8091/", token)
    assert line == ("& ([scriptblock]::Create((irm 'http://192.0.2.10:8091/api/v2/model-pc/setup.ps1'))) "
                    f"-Url 'http://192.0.2.10:8091' -Token '{token}'")
    assert model_pc.setup_line("https://logos.example.org", token).count("'https://logos.example.org'") == 1


@pytest.mark.parametrize("url", ["", "ftp://192.0.2.10", "http://192.0.2.10'; calc; '", "http://192.0.2.10 -x",
                                 "http://192.0.2.10/$(calc)", "http://192.0.2.10/`calc`", "http://a/b;c"])
def test_the_setup_line_refuses_an_address_that_could_break_out_of_its_quotes(url):
    with pytest.raises(ValueError):
        model_pc.setup_line(url, "a" * 43)


@pytest.mark.parametrize("token", ["", "short", "a" * 19, "a" * 30 + "'", "a" * 30 + " b", "a" * 30 + ";"])
def test_the_setup_line_refuses_a_token_logos_did_not_make(token):
    with pytest.raises(ValueError):
        model_pc.setup_line("http://192.0.2.10:8091", token)


def test_a_new_token_fits_the_setup_line(tmp_path):
    token = model_pc.new_token(tmp_path / "pc.json")
    assert token in model_pc.setup_line("http://192.0.2.10:8091", token)


def test_the_scripts_served_are_the_repos_files_and_hold_no_token():
    from pathlib import Path
    root = Path(model_pc.__file__).resolve().parents[1] / "infra" / "gpu-pc"
    for served, name in model_pc.SCRIPTS.items():
        text = (root / name).read_text()
        assert text.startswith(f"# {name}:"), served
        assert f"/api/v2/model-pc/{served}" in model_pc.SCRIPT_PATHS
    setup = (root / "logos-pc-setup.ps1").read_text()
    assert "/api/v2/model-pc/watch.ps1" in setup and "logos-link.json" in setup
    assert "RemoteAddress LocalSubnet" in setup               # the firewall opens to the local network only
    assert "config.yaml" not in setup.split("param(")[1]       # the setup never writes llama-swap's config


# ── downloads (7 Dec) ───────────────────────────────────────────────────────

QWEN = "qwen/qwen4-35b-a3b"


def _linked(tmp_path):
    p = tmp_path / "pc.json"
    model_pc.new_token(p)
    return p


def test_a_download_is_asked_of_the_pc_as_files_on_huggingface_with_their_sizes(tmp_path):
    p = _linked(tmp_path)
    model_pc.ask_download(QWEN, p)
    model_pc.ask_download(QWEN, p)                                   # asked twice is asked once
    want = model_pc.sync({}, p)["downloads"]
    c = model_pc.CATALOGUE[QWEN]
    assert want == [{"repo": c["repo"], "file": c["model"]["file"], "size": c["model"]["size"]},
                    {"repo": c["repo"], "file": c["mmproj"]["file"], "size": c["mmproj"]["size"]}]
    assert model_pc.view(p)["downloads"][0]["state"] == "asked"


def test_only_a_model_from_the_catalogue_and_only_on_a_linked_pc(tmp_path):
    with pytest.raises(ValueError):
        model_pc.ask_download("someone/anything", _linked(tmp_path))
    with pytest.raises(ValueError):
        model_pc.ask_download(QWEN, tmp_path / "not-linked.json")


def test_progress_is_what_the_pc_reported_and_never_more_than_the_file(tmp_path):
    p = _linked(tmp_path)
    model_pc.ask_download(QWEN, p)
    c = model_pc.CATALOGUE[QWEN]
    model_pc.sync({"downloads": [{"file": c["model"]["file"], "got": 10 ** 12, "state": "downloading"},
                                 {"file": "../evil.gguf", "got": 5, "state": "done"},
                                 {"file": c["mmproj"]["file"], "got": 7, "state": "made up"}]}, p)
    d = model_pc.view(p)["downloads"][0]
    assert d["got"] == c["model"]["size"] + 7 and d["state"] == "downloading" and d["size"] == c["model"]["size"] + c["mmproj"]["size"]


def test_a_problem_on_the_pc_shows(tmp_path):
    p = _linked(tmp_path)
    model_pc.ask_download(QWEN, p)
    model_pc.sync({"downloads": [{"file": model_pc.CATALOGUE[QWEN]["model"]["file"], "got": 0, "state": "no room"}]}, p)
    assert model_pc.view(p)["downloads"][0]["state"] == "no room"


def test_when_every_file_is_there_the_model_is_added_with_logoss_own_paths(tmp_path):
    p = _linked(tmp_path)
    model_pc.ask_download(QWEN, p)
    c = model_pc.CATALOGUE[QWEN]
    before = model_pc.sync({"downloads": [{"file": c["model"]["file"], "got": c["model"]["size"], "state": "done"}]}, p)
    assert before["models"] == [] and before["downloads"]             # one of two files: still asked for
    after = model_pc.sync({"downloads": [{"file": c["model"]["file"], "got": c["model"]["size"], "state": "done"},
                                         {"file": c["mmproj"]["file"], "got": c["mmproj"]["size"], "state": "done"}]}, p)
    assert after["downloads"] == []
    (m,) = after["models"]
    assert m["id"] == QWEN and m["model"] == "C:\\llama\\models\\" + c["model"]["file"]
    assert m["mmproj"].endswith("\\" + c["mmproj"]["file"]) and m["window"] == 135168 and m["parallel"] == 1
    assert after["revision"] == model_pc.revision(model_pc.load(p))   # the PC applies it on this very answer


def test_a_model_already_on_the_list_keeps_its_settings(tmp_path):
    p = _linked(tmp_path)
    model_pc.put_model({"id": QWEN, "model": "C:\\models\\mine.gguf", "window": 8192}, p)
    model_pc.ask_download(QWEN, p)
    c = model_pc.CATALOGUE[QWEN]
    after = model_pc.sync({"downloads": [{"file": c[k]["file"], "got": c[k]["size"], "state": "done"} for k in ("model", "mmproj")]}, p)
    assert after["downloads"] == [] and after["models"][0]["model"] == "C:\\models\\mine.gguf"
    assert model_pc.view(p)["catalogue"][0]["have"] is True


def test_stopping_a_download_stops_asking(tmp_path):
    p = _linked(tmp_path)
    model_pc.ask_download(QWEN, p)
    model_pc.cancel_download(QWEN, p)
    assert model_pc.sync({}, p)["downloads"] == [] and model_pc.view(p)["downloads"] == []


def test_the_catalogues_settings_are_ones_logos_accepts():
    for mid, c in model_pc.CATALOGUE.items():
        model_pc.clean({"id": mid, "model": model_pc.DOWNLOAD_DIR + "\\" + c["model"]["file"], **c["settings"]})
        assert re.fullmatch(r"[A-Za-z0-9._-]+/[A-Za-z0-9._-]+", c["repo"]) and c["model"]["size"] > 0


def test_the_watcher_checks_what_it_is_asked_to_download():
    from pathlib import Path
    text = (Path(model_pc.__file__).resolve().parents[1] / "infra/gpu-pc/logos-gpu-watch.ps1").read_text()
    assert "https://huggingface.co/$repo/resolve/main/$file" in text       # one site, never an address from Logos
    assert "$repo -notmatch" in text and "$file -notmatch" in text
    # Kept under its own name, or the one Logos gives for it ("as", watcher 8), checked as a file name too.
    assert "Join-Path $ModelsDir $kept" in text and "$kept -notmatch '^[A-Za-z0-9][A-Za-z0-9._\\-]{0,150}\\.gguf$'" in text


# ── the watcher keeps itself current (7 Dec) ────────────────────────────────

WATCH = REPO / "infra" / "gpu-pc" / "logos-gpu-watch.ps1"


def test_the_served_watchers_version_is_read_from_its_version_line(tmp_path):
    assert model_pc.watcher_version("# a\n$Version  = '12'   # told to Logos\n") == "12"
    assert model_pc.watcher_version("# a\r\n$Version = '4'\r\n") == "4"
    assert model_pc.watcher_version("    if ($x) { $Version = '9' }\n") == ""        # only the line that sets it
    assert model_pc.watcher_version("$Version = 'x; calc'\n") == "" and model_pc.watcher_version("") == ""
    served = model_pc.served_watcher()
    assert served == {"version": "12", "sha256": hashlib.sha256(WATCH.read_bytes()).hexdigest()}
    f = tmp_path / "w.ps1"
    f.write_bytes(b"# w\r\n$Version = '7'\r\n")
    assert model_pc.served_watcher(f) == {"version": "7", "sha256": hashlib.sha256(f.read_bytes()).hexdigest()}
    f.write_bytes(b"# w\r\n$Version = '10'\r\n")                                    # the file changed: read again
    assert model_pc.served_watcher(f)["version"] == "10"
    f.write_bytes(b"# no version here\n")
    assert model_pc.served_watcher(f) == {"version": "", "sha256": ""}               # nothing to update to
    assert model_pc.served_watcher(tmp_path / "missing.ps1") == {"version": "", "sha256": ""}
    assert model_pc.served_watcher() == served


def test_the_answer_names_the_served_watcher_and_nothing_to_run(tmp_path):
    p = _linked(tmp_path)
    want = model_pc.sync({"watcher": "3"}, p)
    assert want["watcher"] == model_pc.served_watcher() and len(want["watcher"]["sha256"]) == 64
    assert set(want) == ANSWER


def _serving(monkeypatch, version):
    monkeypatch.setattr(model_pc, "served_watcher", lambda file=None: {"version": version, "sha256": "0" * 64 if version else ""})


def _call(p, monkeypatch, at, **body):
    monkeypatch.setattr(model_pc.time, "time", lambda: at)
    model_pc.sync(body, p)


def test_the_view_says_when_the_pcs_watcher_is_not_the_one_served(tmp_path, monkeypatch):
    p = _linked(tmp_path)
    _serving(monkeypatch, "5")
    t = 1_800_000_000
    _call(p, monkeypatch, t, watcher="5")
    v = model_pc.view(p, now=t)
    assert v["watcher"] == "5" and v["watcher_served"] == "5" and v["watcher_state"] == "" and v["watcher_error"] == ""
    # Versions 1 to 3 (and one that names none) cannot update themselves: old at once.
    for old in ("3", "1", "", "x"):
        _call(p, monkeypatch, t, watcher=old)
        assert model_pc.view(p, now=t)["watcher_state"] == "old", old
    # Version 4 can: updating for a few minutes of calls that follow one another, old after.
    for dt in range(0, model_pc.UPDATING_FOR + 40, 10):
        _call(p, monkeypatch, t + dt, watcher="4")
        assert model_pc.view(p, now=t + dt)["watcher_state"] == ("updating" if dt <= model_pc.UPDATING_FOR else "old"), dt
    late = t + model_pc.UPDATING_FOR + 30
    assert model_pc.view(p, now=late + model_pc.QUIET_AFTER + 1)["watcher_state"] == ""    # a quiet PC: that is said instead
    # The PC was off for a day: it gets its few minutes again.
    _call(p, monkeypatch, late + 86400, watcher="4")
    assert model_pc.view(p, now=late + 86400)["watcher_state"] == "updating"
    # Logos now serves another version: the count starts again.
    for dt in range(10, model_pc.UPDATING_FOR, 10):
        _call(p, monkeypatch, late + 86400 + dt, watcher="4")
    _serving(monkeypatch, "6")
    _call(p, monkeypatch, late + 86400 + model_pc.UPDATING_FOR, watcher="4")
    _call(p, monkeypatch, late + 86400 + model_pc.UPDATING_FOR + 10, watcher="4")
    assert model_pc.view(p, now=late + 86400 + model_pc.UPDATING_FOR + 10)["watcher_state"] == "updating"
    # It tried and could not: old, with what it said (cut to a line).
    _call(p, monkeypatch, t, watcher="4", update_error="the file fetched does not have the sha256 Logos named" + "x" * 500)
    v = model_pc.view(p, now=t)
    assert v["watcher_state"] == "old" and v["watcher_error"].startswith("the file fetched") and len(v["watcher_error"]) == 300
    # Updated: nothing more to say.
    _call(p, monkeypatch, t, watcher="6")
    assert model_pc.view(p, now=t)["watcher_state"] == "" and "behind" not in model_pc.load(model_pc.seen_path(p))
    # No watcher file to serve: nothing is said, and the answer names no version.
    _serving(monkeypatch, "")
    _call(p, monkeypatch, t, watcher="3")
    assert model_pc.view(p, now=t)["watcher_state"] == ""


def test_the_watcher_updates_itself_only_from_the_hashed_file_and_never_in_a_loop():
    """The PowerShell side is not run here; these hold it to what the Logos side and the docs promise."""
    ps = WATCH.read_text()
    assert ps.startswith("# logos-gpu-watch.ps1:") and "'^# logos-gpu-watch\\.ps1:'" in ps     # the first line it checks for
    assert "update_error = [string]$script:UpdateError" in ps
    update = ps.split("function Update-Watcher {")[1].split("function Sync-Logos")[0]
    assert "$script:LogosUrl + '/api/v2/model-pc/watch.ps1'" in update and "Authorization" not in update   # public path, no token sent
    assert "Get-FileHash -LiteralPath $new -Algorithm SHA256" in update and "$got -ne $sha" in update
    assert update.index("$got -ne $sha") < update.index("Move-Item -LiteralPath $new -Destination $Self")   # checked before it replaces
    assert "if ($v -eq $Version)" in update and "if ($says -eq $Version)" in update   # the same version: nothing to do
    assert "Parser]::ParseFile($new" in update                                       # a file that does not parse is not put in place
    assert '$previous = "$Self.previous"' in update and "Copy-Item -LiteralPath $Self -Destination $previous" in update
    assert update.count("-lt 3600") == 2 and "Read-Json $UpdateFile" in update        # once an hour, also across restarts
    assert update.index("Write-Update $sha $false") < update.index("Invoke-WebRequest")   # the try is noted before it is made
    # Logos's answer gives a version and a hash; no text from it is ever run.
    assert "$want.watcher" in ps and "Invoke-Expression" not in ps and "iex " not in ps and "-EncodedCommand" not in ps
    assert "[scriptblock]" not in ps.lower() and "-Command" not in ps
    # One watcher at a time, and the restart goes through the scheduled task.
    assert ps.count("Global\\LogosGpuWatch") == 2 and "another watcher is running" not in ps   # a second copy stops quietly (the task starts one every 5 minutes)
    assert "schtasks /Run /TN $Task" in ps and "-WatcherPid $PID" in ps
    setup = (WATCH.parent / "logos-pc-setup.ps1").read_text()
    assert "logos-gpu-restart.ps1" in setup                                          # the setup stops a restart in progress too


def test_a_model_server_that_says_nothing_is_found_out_in_a_second():
    """A stopped model server on Windows drops the connection without refusing it (7 Dec: the Models page waited
    about 15 seconds). 192.0.2.1 is an address nothing answers at."""
    import socket
    import time as _t
    t = _t.monotonic()
    assert dashboard_api._port_answers("http://192.0.2.1:8080", timeout=0.3) is False
    assert _t.monotonic() - t < 2
    srv = socket.socket(); srv.bind(("127.0.0.1", 0)); srv.listen(1)
    try:
        assert dashboard_api._port_answers(f"http://127.0.0.1:{srv.getsockname()[1]}") is True
    finally:
        srv.close()
    assert dashboard_api._port_answers("not an address") is False


# ── games by process name, and downloads that wait for a game (7 Dec, watcher 5) ──

@pytest.mark.parametrize("raw,name", [("javaw", "javaw"), ("  Game.exe ", "Game"), ("My Game.EXE", "My Game"),
                                      ("a_b-c.d", "a_b-c.d"), ("x" * 60, "x" * 60)])
def test_a_game_is_a_process_name_with_or_without_exe(raw, name):
    assert model_pc.game_name(raw) == name


@pytest.mark.parametrize("raw", ["", ".exe", "x" * 61, "C:\\Games\\a.exe", "a/b", "a;b", "-flag", " ", "a\nb", "é", None, 5, ["a"]])
def test_a_name_that_is_not_a_plain_process_name_is_refused(raw):
    with pytest.raises(ValueError):
        model_pc.game_name(raw)


def test_games_are_kept_once_whatever_the_case_and_at_most_fifty(tmp_path):
    p = _linked(tmp_path)
    model_pc.add_game("javaw.exe", "games", p)
    with pytest.raises(ValueError, match="already"):
        model_pc.add_game("JAVAW", "games", p)
    with pytest.raises(ValueError, match="games list"):
        model_pc.add_game("Javaw", "not_games", p)                  # not on both lists
    model_pc.add_game("Launcher", "not_games", p)
    with pytest.raises(ValueError):
        model_pc.add_game("x", "somewhere", p)
    for i in range(model_pc.MAX_GAMES - 1):
        model_pc.add_game(f"game{i}", "games", p)
    with pytest.raises(ValueError, match="At most 50"):
        model_pc.add_game("one-more", "games", p)
    model_pc.remove_game("JAVAW.exe", "games", p)                   # removed whatever the case, with .exe or not
    conf = model_pc.load(p)
    assert "javaw" not in conf["games"] and len(conf["games"]) == 49 and conf["not_games"] == ["Launcher"]
    assert stat.S_IMODE(p.stat().st_mode) == 0o600


def test_the_games_go_to_the_pc_in_the_answer_and_show_in_the_view(tmp_path):
    p = _linked(tmp_path)
    assert {k: model_pc.sync({}, p)[k] for k in ("games", "not_games", "look")} == {"games": [], "not_games": [], "look": 0}
    model_pc.add_game("Example Game", "games", p)
    model_pc.add_game("ExampleLauncher", "not_games", p)
    model_pc.ask_look(p)
    want = model_pc.sync({"watcher": "5"}, p)
    assert want["games"] == ["Example Game"] and want["not_games"] == ["ExampleLauncher"] and want["look"] == 1
    v = model_pc.view(p)
    assert v["games"] == ["Example Game"] and v["not_games"] == ["ExampleLauncher"] and v["look"] == 1
    assert model_pc.revision(model_pc.load(p)) == want["revision"]            # games never restart the model server


def test_what_runs_now_is_kept_as_names_only_and_at_most_eight(tmp_path, monkeypatch):
    p = _linked(tmp_path)
    t = 1_800_000_000
    raw = (["Game", "game", "C:\\Users\\<you>\\x.exe", "a" * 61, 7, None, {"name": "x"}, "Browser.exe", "x" * 500]
           + [f"P{i}" for i in range(20)])
    monkeypatch.setattr(model_pc.time, "time", lambda: t)
    model_pc.sync({"running_now": raw}, p)
    v = model_pc.view(p, now=t)
    assert v["running_now"] == ["Game", "Browser", "P0", "P1", "P2", "P3", "P4", "P5"] and v["running_now_at"] == t
    # A call without it keeps what the PC saw last, and when; a new look replaces it.
    monkeypatch.setattr(model_pc.time, "time", lambda: t + 10)
    model_pc.sync({"watcher": "5"}, p)
    v = model_pc.view(p, now=t + 10)
    assert v["running_now"][0] == "Game" and v["running_now_at"] == t
    model_pc.sync({"running_now": "not a list"}, p)
    assert model_pc.view(p, now=t + 10)["running_now"] == []


def test_the_games_the_pc_counted_are_remembered_by_name_newest_first(tmp_path, monkeypatch):
    """7 Dec: games found by folder showed nowhere. The game the PC pauses for, and (watcher 7) every running program
    it counts, are remembered: names only, at most 20, with when, and whether the name was on the list then."""
    p = _linked(tmp_path)
    model_pc.add_game("ExampleCraft", "games", p)
    t = 1_800_000_000
    monkeypatch.setattr(model_pc.time, "time", lambda: t)
    model_pc.sync({"watcher": "6", "game": "Valorant-Win64-Shipping"}, p)          # a watcher before 7: the game only
    v = model_pc.view(p, now=t)
    assert v["seen_games"] == [{"name": "Valorant-Win64-Shipping", "at": t, "how": "folder"}] and v["running_games"] == []
    monkeypatch.setattr(model_pc.time, "time", lambda: t + 60)
    model_pc.sync({"watcher": "7", "game": "", "running_now": ["ExampleCraft", "Browser"],
                   "running_games": ["examplecraft", "C:\\Games\\x.exe", "Other.exe", 5]}, p)
    v = model_pc.view(p, now=t + 60)
    assert v["running_games"] == ["examplecraft", "Other"]
    assert v["seen_games"] == [{"name": "examplecraft", "at": t + 60, "how": "name"}, {"name": "Other", "at": t + 60, "how": "folder"},
                               {"name": "Valorant-Win64-Shipping", "at": t, "how": "folder"}]
    # A call that did not look keeps what it saw, and does not refresh those games' time.
    monkeypatch.setattr(model_pc.time, "time", lambda: t + 70)
    model_pc.sync({"watcher": "7", "game": "Valorant-Win64-Shipping"}, p)
    v = model_pc.view(p, now=t + 70)
    assert v["running_games"] == ["examplecraft", "Other"] and v["seen_games"][0] == {"name": "Valorant-Win64-Shipping", "at": t + 70, "how": "folder"}
    assert [g["at"] for g in v["seen_games"][1:]] == [t + 60, t + 60]
    # At most 20, the oldest go; a name that is not a process name is never kept.
    for i in range(25):
        monkeypatch.setattr(model_pc.time, "time", lambda i=i: t + 100 + i)
        model_pc.sync({"game": f"G{i}"}, p)
    model_pc.sync({"game": "C:\\Users\\<you>\\game.exe"}, p)
    seen = model_pc.view(p)["seen_games"]
    assert len(seen) == model_pc.MAX_SEEN_GAMES and seen[0]["name"] == "G24" and seen[-1]["name"] == "G5"
    assert not any("\\" in g["name"] for g in seen)
    # What a hand-edited file holds is checked again.
    raw = json.loads(model_pc.seen_path(p).read_text())
    raw["seen_games"] = [{"name": "a/b", "at": 1, "how": "folder"}, {"name": "Ok", "at": "x", "how": "folder"}, {"name": "Ok2", "at": 1, "how": "?"}, "x"]
    model_pc.seen_path(p).write_text(json.dumps(raw))
    model_pc.sync({}, p)
    assert model_pc.view(p)["seen_games"] == []


def test_a_watcher_before_5_still_syncs_without_the_new_fields(tmp_path):
    p = _linked(tmp_path)
    model_pc.ask_download(QWEN, p)
    c = model_pc.CATALOGUE[QWEN]
    want = model_pc.sync({"watcher": "4", "running": True, "game": "",
                          "downloads": [{"file": c["model"]["file"], "got": 5, "state": "downloading"}]}, p)
    assert want["downloads"] and set(want) == ANSWER
    v = model_pc.view(p)
    assert v["running_now"] == [] and v["running_now_at"] is None and v["downloads"][0]["state"] == "downloading"
    assert "game" not in v["downloads"][0]


def test_a_download_waiting_for_a_game_says_paused_and_which_game(tmp_path):
    p = _linked(tmp_path)
    model_pc.ask_download(QWEN, p)
    c = model_pc.CATALOGUE[QWEN]
    model_pc.sync({"game": "ExampleShooter", "paused_for": "ExampleShooter",
                   "downloads": [{"file": c["model"]["file"], "got": 9, "state": "paused"},
                                 {"file": c["mmproj"]["file"], "got": 0, "state": "paused"}]}, p)
    d = model_pc.view(p)["downloads"][0]
    assert d["state"] == "paused" and d["game"] == "ExampleShooter" and d["got"] == 9
    # One file whole while the other waits: still paused; a problem still wins.
    model_pc.sync({"paused_for": "ExampleShooter", "downloads": [{"file": c["model"]["file"], "got": c["model"]["size"], "state": "done"},
                                                                 {"file": c["mmproj"]["file"], "got": 0, "state": "paused"}]}, p)
    assert model_pc.view(p)["downloads"][0]["state"] == "paused"
    model_pc.sync({"downloads": [{"file": c["model"]["file"], "got": 0, "state": "no room"},
                                 {"file": c["mmproj"]["file"], "got": 0, "state": "paused"}]}, p)
    assert model_pc.view(p)["downloads"][0]["state"] == "no room"


def test_the_api_keeps_the_games_and_asks_the_pc_to_look(tmp_path, monkeypatch):
    role = {"v": "admin"}

    async def flow():
        async with TestClient(TestServer(_app(tmp_path, monkeypatch, role))) as c:
            c.session.cookie_jar.update_cookies({"csrf_token": "t"})
            h = {"X-CSRF-Token": "t"}
            await c.post("/api/v2/models/pc/link", headers=h)
            r = await c.post("/api/v2/models/pc/add-game", json={"name": "Example.exe"}, headers=h)
            assert r.status == 200 and (await r.json())["games"] == ["Example"]
            r = await c.post("/api/v2/models/pc/add-game", json={"name": "example"}, headers=h)
            assert r.status == 400 and "already" in (await r.json())["error"]
            r = await c.post("/api/v2/models/pc/add-game", json={"name": "a|b"}, headers=h)
            assert r.status == 400 and "letters, digits" in (await r.json())["error"]
            r = await c.post("/api/v2/models/pc/add-game", json={"name": "Launcher", "list": "not_games"}, headers=h)
            assert (await r.json())["not_games"] == ["Launcher"]
            r = await c.post("/api/v2/models/pc/remove-game", json={"name": "Example"}, headers=h)
            assert (await r.json())["games"] == []
            assert (await (await c.post("/api/v2/models/pc/look", headers=h)).json())["look"] == 1
            role["v"] = "user"
            assert (await c.post("/api/v2/models/pc/add-game", json={"name": "x"}, headers=h)).status == 403
    asyncio.run(flow())


def test_the_watcher_pauses_downloads_for_a_game_and_uses_the_games_from_logos():
    """The PowerShell side is not run here (no PowerShell on the server): these hold version 5 to its promises."""
    ps = WATCH.read_text()
    assert re.search(r"^\$Version\s*=\s*'12'", ps, re.M)
    find = ps.split("function Find-Games {")[1].split("\n}\n")[0]
    assert "function Find-Game { Find-Games | Select-Object -First 1 }" in ps                  # one rule for both
    assert "$script:Games" in find and "$script:NeverGames" in find and "$GameDirs" in find and "$Extra" in find   # added to, not instead of
    assert "$never -notcontains $name" in find
    sync = ps.split("function Sync-Logos")[1].split("\n}\n")[0]
    assert "Get-Names $want.games" in sync and "Get-Names $want.not_games" in sync
    assert "paused_for = [string]$script:PausedFor" in sync and "Sync-Downloads $want.downloads $script:PausedFor" in sync
    dl = ps.split("function Sync-Downloads")[1].split("\n}\n")[0]
    assert "$state = 'paused'" in dl
    assert dl.index("elseif ($pausedFor)") < dl.index("Start-Process curl.exe")            # no curl started while paused
    loop = ps.split("while ($true) {")[1]
    assert loop.index("Stop-Downloads") < loop.index("Sync-Logos")                         # stopped even when Logos is not reached
    assert "-lt $QuietFor" in loop                                                          # and resumed after the same quiet time
    stop = ps.split("function Stop-Downloads")[1].split("\n}\n")[0]
    assert "Name='curl.exe'" in stop and "$line.Contains($ModelsDir)" in stop and "Remove-Item" not in stop   # the .part stays
    # What runs now: names only, at most 8, from programs with a window; never paths, titles or users.
    now = ps.split("function Get-RunningNow {")[1].split("\n}\n")[0]
    assert "MainWindowHandle" in now and "-ge 8" in now and "[string]$p.Name" in now
    for leak in ("MainWindowTitle", ".Path", "UserName", "CommandLine", "GetOwner"):
        assert leak not in now
    assert "running_now = @(Get-RunningNow)" in sync and "-ge 300" in sync and "$script:LookNext" in sync
    # Watcher 7: the running programs it counts as games, by the same rules (Find-Games), names only, at most 8.
    games = ps.split("function Get-RunningGames {")[1].split("\n}\n")[0]
    assert "@(Find-Games)" in games and "-ge 8" in games and "$NameRule" in games
    for leak in ("MainWindowTitle", ".Path", "UserName", "CommandLine", "GetOwner"):
        assert leak not in games
    assert "running_games = @(Get-RunningGames)" in sync
    assert not re.search(r"C:\\Users\\(?!<you>)[A-Za-z]", ps)                               # public repo: no real profile


def test_the_served_watcher_is_version_12_with_its_own_sha():
    served = model_pc.served_watcher()
    assert served["version"] == "12" and served["sha256"] == hashlib.sha256(WATCH.read_bytes()).hexdigest()


def test_riot_games_count_as_games_and_its_launchers_never_do():
    """7 Dec (watcher 6): Valorant was not counted (Riot's folder was not a games folder); its launchers are not games."""
    ps = WATCH.read_text()
    dirs = ps.split("$GameDirs = @(")[1].split(")")[0]
    never = ps.split("$NotGames = @(")[1].split(")")[0]
    assert "'\\Riot Games\\'" in dirs
    for name in ("RiotClientServices", "RiotClientUx", "LeagueClient", "LeagueClientUx"):
        assert f"'{name}'" in never, name


def test_a_name_taken_off_the_list_does_not_come_back_as_a_games_folder_one_8_dec(tmp_path, monkeypatch):
    """8 Dec: a program taken off the games list came back under it as "in a games folder": the PC's next report,
    made with the old list, still counted it. What the PC said of it is forgotten, and for 15 minutes it is not
    remembered again; after that a program really in a games folder is counted again."""
    p = _linked(tmp_path)
    t = 1_800_000_000
    monkeypatch.setattr(model_pc.time, "time", lambda: t)
    model_pc.add_game("ExampleChat.Root", "games", p)
    model_pc.sync({"watcher": "7", "game": "ExampleChat.Root", "running_now": ["ExampleChat.Root"], "running_games": ["ExampleChat.Root"]}, p)
    model_pc.remove_game("ExampleChat.Root", "games", p)
    v = model_pc.view(p, now=t)
    assert v["games"] == [] and v["running_games"] == [] and v["seen_games"] == []
    # The PC's next call still has the old list: what it counts by that name is not kept.
    monkeypatch.setattr(model_pc.time, "time", lambda: t + 300)
    model_pc.sync({"watcher": "7", "game": "ExampleChat.Root", "running_now": ["ExampleChat.Root"], "running_games": ["ExampleChat.Root"]}, p)
    v = model_pc.view(p, now=t + 300)
    assert v["running_games"] == [] and v["seen_games"] == [] and v["running_now"] == ["ExampleChat.Root"]
    # Once the PC has had time to take the new list, what it counts is its own rule again.
    monkeypatch.setattr(model_pc.time, "time", lambda: t + 16 * 60)
    model_pc.sync({"watcher": "7", "game": "", "running_now": ["ExampleChat.Root"], "running_games": ["ExampleChat.Root"]}, p)
    assert model_pc.view(p, now=t + 16 * 60)["seen_games"] == [{"name": "ExampleChat.Root", "at": t + 16 * 60, "how": "folder"}]


# ── a Linux computer (11 Dec): its own set-up line, watcher and paths ────────

LINUX_WATCH = REPO / "infra" / "gpu-pc" / "logos-gpu-watch.py"
LINUX_GGUF = "/home/alex/llama/models/Model-Q4_K_M.gguf"


def test_the_linux_setup_line_is_for_a_terminal_and_checks_the_same_address_and_token():
    token = "a" * 43
    assert model_pc.setup_line("http://192.0.2.10:8091/", token, "linux") == (
        "curl -fsSL 'http://192.0.2.10:8091/api/v2/model-pc/linux-setup.sh' | bash -s -- "
        f"--url 'http://192.0.2.10:8091' --token '{token}'")
    assert model_pc.setup_line("http://192.0.2.10:8091", token, "windows") == model_pc.setup_line("http://192.0.2.10:8091", token)
    for url in ["", "ftp://192.0.2.10", "http://192.0.2.10'; rm -rf ~; '", "http://192.0.2.10 -x", "http://192.0.2.10/$(id)",
                "http://192.0.2.10/`id`", "http://a/b;c", "http://a/b|sh", "http://a/b\nid"]:
        with pytest.raises(ValueError):
            model_pc.setup_line(url, token, "linux")
    for bad in ["short", "a" * 30 + "'", "a" * 30 + " b", "a" * 30 + ";", "a" * 30 + "$(id)"]:
        with pytest.raises(ValueError):
            model_pc.setup_line("http://192.0.2.10:8091", bad, "linux")
    with pytest.raises(ValueError):
        model_pc.setup_line("http://192.0.2.10:8091", token, "macos")


def test_the_link_gives_the_line_for_the_system_chosen_and_remembers_it(tmp_path, monkeypatch):
    role = {"v": "admin"}

    async def flow():
        async with TestClient(TestServer(_app(tmp_path, monkeypatch, role))) as c:
            c.session.cookie_jar.update_cookies({"csrf_token": "t"})
            h = {"X-CSRF-Token": "t"}
            url = "http://192.0.2.10:8091"
            r = await (await c.post("/api/v2/models/pc/link", json={"url": url}, headers=h)).json()
            assert r["line"].startswith("& ([scriptblock]") and r["os"] == "windows"          # not said: Windows, as before
            old = r["token"]
            r = await c.post("/api/v2/models/pc/link", json={"url": url, "os": "macos"}, headers=h)
            assert r.status == 400 and "Windows or Linux" in (await r.json())["error"]
            assert (await c.post(model_pc.SYNC_PATH, json={}, headers={"Authorization": f"Bearer {old}"})).status == 200   # refused: the old token stays
            r = await (await c.post("/api/v2/models/pc/link", json={"url": url, "os": "linux"}, headers=h)).json()
            assert r["line"] == model_pc.setup_line(url, r["token"], "linux") and r["os"] == "linux"
            assert (await (await c.get("/api/v2/models/pc")).json())["os"] == "linux"
            r = await (await c.post("/api/v2/models/pc/link", json={"url": url, "os": "windows"}, headers=h)).json()
            assert r["line"] == model_pc.setup_line(url, r["token"]) and r["os"] == "windows"
            # 11 Dec: "also download" is kept with the link and nothing is asked for yet; only a plain true counts.
            assert r["first"] == {"state": "waiting", "id": None, "wanted": False} and r["downloads"] == []
            r = await (await c.post("/api/v2/models/pc/link", json={"url": url, "os": "windows", "first": "yes"}, headers=h)).json()
            assert r["first"]["wanted"] is False
            r = await (await c.post("/api/v2/models/pc/link", json={"url": url, "os": "windows", "first": True}, headers=h)).json()
            assert r["first"] == {"state": "waiting", "id": None, "wanted": True} and r["downloads"] == []
            want = await (await c.post(model_pc.SYNC_PATH, json={"watcher": "8", "hardware": card(8, 16)}, headers={"Authorization": f"Bearer {r['token']}"})).json()
            assert [d["file"] for d in want["downloads"]][0] == "Qwen3.6-35B-A3B-UD-IQ3_XXS.gguf"   # 11 Dec: with its experts in memory
    asyncio.run(flow())


def test_what_the_watcher_says_it_is_counts_over_what_was_chosen(tmp_path):
    p = tmp_path / "pc.json"
    model_pc.new_token(p, "windows")
    assert model_pc.view(p)["os"] == "windows"
    model_pc.sync({"watcher": "linux.1", "models_dir": "/home/alex/llama/models"}, p)     # a Linux watcher calls with that token
    assert model_pc.view(p)["os"] == "linux"
    model_pc.new_token(p)                                    # linked again without saying: still what the watcher said
    assert model_pc.view(p)["os"] == "linux"
    model_pc.new_token(p, "windows")                         # linked again as Windows: what the Linux one said is forgotten
    v = model_pc.view(p)
    assert v["os"] == "windows" and v["seen_at"] is None and not model_pc.seen_path(p).exists()
    with pytest.raises(ValueError):
        model_pc.new_token(p, "macos")


def test_a_linux_pc_is_told_the_python_watchers_version_and_hash(tmp_path):
    text = LINUX_WATCH.read_text()
    assert text.startswith("# logos-gpu-watch.py:")
    version = model_pc.watcher_version(text)
    assert version.startswith(model_pc.LINUX_VERSION) and re.search(r"^VERSION = '%s'" % re.escape(version), text, re.M)
    linux = {"version": version, "sha256": hashlib.sha256(LINUX_WATCH.read_bytes()).hexdigest()}
    assert model_pc.served_for("linux") == linux and model_pc.served_for("windows") == model_pc.served_watcher() != linux
    p = _linked(tmp_path)
    assert model_pc.sync({"watcher": version}, p)["watcher"] == linux
    assert model_pc.sync({"watcher": "linux.0"}, p)["watcher"] == linux                  # an older Linux watcher too
    assert model_pc.sync({"watcher": "7"}, p)["watcher"] == model_pc.served_watcher()     # a Windows one: the PowerShell file
    # Before its first call: what was chosen at linking.
    q = tmp_path / "other.json"
    model_pc.new_token(q, "linux")
    assert model_pc.sync({}, q)["watcher"] == linux and model_pc.view(q)["watcher_served"] == version


def test_a_linux_watcher_that_is_current_says_nothing_and_an_older_one_updates_itself(tmp_path, monkeypatch):
    p = _linked(tmp_path)
    version = model_pc.served_for("linux")["version"]
    t = 1_800_000_000
    _call(p, monkeypatch, t, watcher=version)
    v = model_pc.view(p, now=t)
    assert v["watcher"] == version == v["watcher_served"] and v["watcher_state"] == ""
    _call(p, monkeypatch, t + 10, watcher="linux.0")
    assert model_pc.view(p, now=t + 10)["watcher_state"] == "updating"                   # every Linux watcher updates itself
    _call(p, monkeypatch, t + 20, watcher="linux.0", update_error="the file fetched does not have the sha256 Logos named")
    assert model_pc.view(p, now=t + 20)["watcher_state"] == "old"


def test_the_linux_scripts_are_served_without_a_session_as_the_repos_own_bytes(tmp_path, monkeypatch):
    for name in ("linux-setup.sh", "watch.py"):
        assert f"/api/v2/model-pc/{name}" in model_pc.SCRIPT_PATHS and f"/api/v2/model-pc/{name}" in middleware._PUBLIC_PATHS

    async def flow():
        async with TestClient(TestServer(_app(tmp_path, monkeypatch, {"v": "user"}))) as c:
            got = await c.get("/api/v2/model-pc/watch.py")
            assert got.status == 200 and await got.read() == LINUX_WATCH.read_bytes()      # what the hash in the answer names
            got = await c.get("/api/v2/model-pc/linux-setup.sh")
            assert got.status == 200 and (await got.text()).startswith("# logos-linux-setup.sh:")
            assert (await c.get("/api/v2/model-pc/other.sh")).status == 404
    asyncio.run(flow())


def test_a_linux_path_is_accepted_whole_and_plain_only():
    m = model_pc.clean({"id": "a", "model": LINUX_GGUF, "mmproj": "/home/alex/llama/models/mm proj.gguf"})
    assert m["model"] == LINUX_GGUF and m["mmproj"].endswith("/mm proj.gguf")
    for bad in ['/home/alex/a".gguf', "/home/alex/a'.gguf", "/home/alex/$HOME/a.gguf", "/home/alex/`id`.gguf", "/home/alex/a.gguf\n-x.gguf",
                "/home/alex/a\\ b.gguf", "/home/alex/../root/a.gguf", "/home//alex/a.gguf", "/home/alex/a|b.gguf", "/home/alex/a;b&c.gguf",
                "/home/alex/*.gguf", "/home/alex/llama/llama-server", "/home/alex/a<b>.gguf"]:
        with pytest.raises(ValueError):
            model_pc.clean({"id": "a", "model": bad})
    assert model_pc.clean({"id": "a", "model": GGUF})["model"] == GGUF                    # a Windows path keeps its backslashes


@pytest.mark.parametrize("folder,kept", [
    ("/home/alex/llama/models", True), ("/srv/ai models/llama/models", True),
    ("home/alex/llama/models", False), ("~/llama/models", False), ("/home/alex/llama/models/", False),
    ("/home/alex/../root", False), ("/home/alex/..", False), ("/home//alex", False), ("/home/alex/$X", False),
    ('/home/alex/"x"', False), ("/home/alex\\models", False), ("/home/alex/a\nb", False), ("C:\\llama\\models", False),
    ("/" + "a" * 400, False), (None, False), (["/home/alex"], False), ("", False)])
def test_the_models_folder_a_linux_pc_names_is_kept_only_as_a_plain_whole_path(folder, kept):
    assert model_pc._report({"models_dir": folder})["models_dir"] == (folder if kept else "")


def test_on_a_linux_pc_a_finished_download_is_added_with_paths_in_its_models_folder(tmp_path):
    p = tmp_path / "pc.json"
    model_pc.new_token(p, "linux")
    model_pc.ask_download(QWEN, p)
    c = model_pc.CATALOGUE[QWEN]
    done = [{"file": c[k]["file"], "got": c[k]["size"], "state": "done"} for k in ("model", "mmproj")]
    # No folder named (or one Logos would not take): nothing is added, and it is still asked for.
    for folder in (None, "/home/alex/$(id)/models", "C:\\llama\\models"):
        waiting = model_pc.sync({"watcher": "linux.1", "downloads": done, "models_dir": folder}, p)
        assert waiting["models"] == [] and waiting["downloads"]
    after = model_pc.sync({"watcher": "linux.1", "downloads": done, "models_dir": "/home/alex/llama/models"}, p)
    (m,) = after["models"]
    assert after["downloads"] == [] and m["id"] == QWEN
    assert m["model"] == "/home/alex/llama/models/" + c["model"]["file"] and m["mmproj"] == "/home/alex/llama/models/" + c["mmproj"]["file"]
    assert "\\" not in m["model"] and after["revision"] == model_pc.revision(model_pc.load(p))
    # The file names are the catalogue's, never the PC's: a made-up "done" file adds nothing.
    model_pc.ask_download("qwen/qwen3.6-35b-a3b-iq3", p)
    again = model_pc.sync({"watcher": "linux.1", "models_dir": "/home/alex/llama/models",
                           "downloads": [{"file": "evil.gguf", "got": 1, "state": "done"}]}, p)
    assert [x["id"] for x in again["models"]] == [QWEN] and again["downloads"]


def test_a_windows_pc_still_gets_its_fixed_folder_whatever_it_names(tmp_path):
    p = tmp_path / "pc.json"
    model_pc.new_token(p, "windows")
    model_pc.ask_download(QWEN, p)
    c = model_pc.CATALOGUE[QWEN]
    after = model_pc.sync({"watcher": "7", "models_dir": "/home/alex/llama/models",
                           "downloads": [{"file": c[k]["file"], "got": c[k]["size"], "state": "done"} for k in ("model", "mmproj")]}, p)
    assert after["models"][0]["model"] == "C:\\llama\\models\\" + c["model"]["file"]


def test_the_linux_watcher_builds_the_command_itself_and_runs_nothing_it_is_sent():
    """Held to the same rules as the PowerShell one; tests/unit/test_linux_watcher.py runs it for real."""
    py = LINUX_WATCH.read_text()
    code = "\n".join(line for line in py.splitlines() if not line.lstrip().startswith("#"))
    for never in ("eval(", "exec(", "os.system", "shell=True", "os.popen", "__import__", "pickle", "import pip", "import requests"):
        assert never not in code, never
    assert model_pc.SYNC_PATH in py and "/api/v2/model-pc/watch.py" in py
    for level in model_pc.THINKING:
        assert f"'{level}'" in py
    for kv in model_pc.KV_CACHE:
        assert f"'{kv}'" in py
    assert "HF = 'https://huggingface.co'" in py and "'%s/%s/resolve/main/%s' % (HF, repo, name)" in py      # one site, never an address from Logos
    update = py.split("def update_watcher():")[1].split("def sync_logos")[0]
    assert "Authorization" not in update                                                   # a public path: the token is not sent
    assert update.index("!= sha") < update.index("os.replace(new, SELF)")                  # checked before it replaces
    assert update.index("write_update(sha, False") < update.index("urllib.request.urlopen")   # the try is noted before it is made
    assert update.count("< 3600") == 2 and "shutil.copyfile(SELF, previous)" in update
    assert not re.search(r"192\.168\.|10\.\d+\.\d+\.\d+|/home/(?!alex)[a-z]", py)             # public repo: no real address or home
    setup = (LINUX_WATCH.parent / "logos-linux-setup.sh").read_text()
    assert "/api/v2/model-pc/watch.py" in setup and "logos-link.json" in setup and "chmod 600" in setup
    assert not re.search(r"192\.168\.|10\.\d+\.\d+\.\d+|/home/(?!alex)[a-z]", setup)


# ── the PC says what it has, and the shelf follows (11 Dec) ─────────────────

G = 2 ** 30
CARD16 = {"gpus": [{"name": "Example Graphics 16", "memory": 16 * G - 2 ** 24, "free": 2 * G}], "memory": 64 * G, "disk_free": 400 * G, "threads": 24}


def card(gb, memory_gb=64):
    return {"gpus": [{"name": "Example card", "memory": int(gb * G * 0.999)}] if gb else [], "memory": memory_gb * G, "disk_free": 900 * G, "threads": 8}


def test_what_the_pc_says_it_has_is_kept_checked_and_shown(tmp_path):
    p = tmp_path / "model-pc.json"
    model_pc.new_token(p)
    assert model_pc.sync({"watcher": "8"}, p)["need_hardware"] is True                 # Logos does not know yet: say it now
    assert model_pc.view(p)["hardware"] is None
    want = model_pc.sync({"watcher": "8", "hardware": {**CARD16, "gpus": [{"name": "Example <b>Graphics</b> 16\n`rm`", "memory": 16 * G - 2 ** 24, "free": 2 * G, "serial": "x"}],
                                                       "user": "alex", "disk_free": -5}}, p)
    assert want["need_hardware"] is False
    v = model_pc.view(p)
    assert v["hardware"] == {"gpus": [{"name": "Example bGraphics/b 16 rm", "memory": 16 * G - 2 ** 24, "free": 2 * G}],   # plain names, nothing else kept
                             "memory": 64 * G, "disk_free": None, "threads": 24}
    assert isinstance(v["hardware_at"], int)
    # It is said rarely: a call without it keeps what was said, and its time.
    at = v["hardware_at"]
    model_pc.sync({"watcher": "8"}, p)
    assert model_pc.view(p)["hardware"] == v["hardware"] and model_pc.view(p)["hardware_at"] == at
    # Nonsense never raises: what is not a report at all leaves what was said, and in one, no figure is made of it.
    for bad in ("x", 7, None, []):
        model_pc.sync({"watcher": "8", "hardware": bad}, p)
        assert model_pc.view(p)["hardware"] == v["hardware"], bad
    for bad in ({"gpus": "x", "memory": "lots", "threads": True}, {"gpus": [{"name": 5, "memory": 10 ** 30}, "x"], "memory": float("nan")},
                {"gpus": [{"name": "", "memory": 1}], "memory": -1, "threads": 10 ** 9, "disk_free": 2 ** 60}):
        model_pc.sync({"watcher": "8", "hardware": bad}, p)
        assert model_pc.view(p)["hardware"] == {"gpus": [], "memory": None, "disk_free": None, "threads": None}, bad
    many = {"gpus": [{"name": "Card %d" % i + "x" * 100, "memory": 8 * G} for i in range(9)]}
    model_pc.sync({"watcher": "8", "hardware": many}, p)
    got = model_pc.view(p)["hardware"]["gpus"]
    assert len(got) == 4 and all(len(g["name"]) <= 60 for g in got)                     # at most four cards, short names
    # A PC linked again as another system is another computer: what the first one had is forgotten.
    model_pc.sync({"watcher": "8", "hardware": CARD16}, p)
    model_pc.new_token(p, "linux")
    assert model_pc.view(p)["hardware"] is None and model_pc.sync({"watcher": "linux.2"}, p)["need_hardware"] is True


def test_both_watchers_read_the_hardware_and_say_it_rarely():
    """The PowerShell side is not run here: these hold version 8 to what the docs say of it."""
    ps = WATCH.read_text()
    hw = ps.split("function Get-GraphicsCards {")[1].split("function Start-Model {")[0]
    assert "nvidia-smi.exe" in hw and "--query-gpu=name,memory.total,memory.free" in hw
    assert "HardwareInformation.qwMemorySize" in hw and "AdapterRAM" not in hw.replace("Win32_VideoController's AdapterRAM stops", "")   # never the figure capped at 4 GB
    assert "Win32_ComputerSystem" in hw and "PSDrive.Free" in hw and "ProcessorCount" in hw
    assert "Get-Command" not in ps and "Invoke-Expression" not in ps
    sync = ps.split("function Sync-Logos($gameName) {")[1]
    assert "TotalSeconds -ge 3600" in sync and "$fields.hardware = Get-Hardware" in sync and "$want.need_hardware -eq $true" in sync
    # Names and sizes only: nothing of the account, the network or the disks' contents.
    for leak in ("SerialNumber", "USERNAME", "MACAddress", "IPAddress", "Win32_BIOS", "ComputerName"):
        assert leak not in hw
    py = (REPO / "infra/gpu-pc/logos-gpu-watch.py").read_text()
    assert model_pc.watcher_version(py) == "linux.5"
    assert "mem_info_vram_total" in py and "/proc" in py and "os.statvfs" in py and "HARDWARE_EVERY = 3600" in py


def test_every_shelf_entry_is_whole_and_fits_the_card_it_is_for():
    from gateway import model_fit
    assert len(model_pc.CATALOGUE) <= 10                                              # a shelf, not a catalogue: few
    for mid, c in {**model_pc.CATALOGUE, **model_pc.TRIALS}.items():                  # and the candidates on trial alike
        assert c["tier"] in model_pc.TIERS and set(c["for"]) <= set(model_pc.PURPOSES) and c["quant"] and c["kv"] > 0, mid
        assert c["quant"] in model_pc.model_parts(c)[0]["file"] and len(c["note"]) <= 140, mid
        s = c["settings"]
        size, picture = model_pc.model_size(c), c.get("mmproj", {}).get("size", 0)
        if c["tier"] == 0:                                                            # no graphics card: 16 GB of memory holds it
            assert model_fit.rate(size, picture, s["window"], card(0, 16), kv=c["kv"])["code"] == "cpu", mid
        else:
            # A card of that size holds it whole; one marked ``partly`` (a mixture of experts) is over the card and
            # is rated as running well there with its experts in memory (11 Dec), on a PC with 64 GB of it.
            fit = model_fit.rate(size, picture, s["window"], card(c["tier"]), kv=c["kv"], experts=s["n_cpu_moe"] is not None)
            assert fit["code"] == ("split" if c.get("partly") else "gpu"), (mid, fit)
            assert bool(fit.get("well")) == bool(c.get("partly")), (mid, fit)
        assert (s["n_cpu_moe"] is None) == bool(c.get("layers")), mid                 # dense: layers known; experts: their own split
        assert bool(c.get("partly")) <= (s["n_cpu_moe"] is not None), mid             # only a mixture of experts is meant to run partly
        for f in model_pc.entry_files(c):
            assert re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,150}\.gguf", model_pc._saved(f)) and f["size"] > 0, mid
        # A model in several files: its parts in order, "<name>-0000N-of-0000M.gguf" with one name, kept under their
        # own names (llama.cpp finds the rest from the first only by those).
        parts = model_pc.model_parts(c)
        if len(parts) > 1:
            names = [model_pc._saved(f) for f in parts]
            stem = re.sub(r"-00001-of-\d{5}\.gguf$", "", names[0])
            assert names == [f"{stem}-{i:05d}-of-{len(parts):05d}.gguf" for i in range(1, len(parts) + 1)], mid
            assert not any(f.get("as") for f in parts) and len({f["file"].rpartition("/")[0] for f in parts}) == 1, mid
    # Two projects' picture parts are never one file on the PC: the same name only for the same file.
    kept = {}
    for c in {**model_pc.CATALOGUE, **model_pc.TRIALS}.values():
        if c.get("mmproj"):
            assert kept.setdefault(model_pc._saved(c["mmproj"]), (c["repo"], c["mmproj"]["size"])) == (c["repo"], c["mmproj"]["size"])
    for tier in model_pc.TIERS:                                                       # something for every size of PC
        assert any(c["tier"] == tier for c in model_pc.CATALOGUE.values()), tier


@pytest.mark.parametrize("hw, first, last_fit", [
    # 11 Dec: a mixture of experts the card and the memory hold between them is with what fits the card, by size.
    (card(8, 16), ["qwen/qwen3.6-35b-a3b-iq3", "qwen/qwen3.5-4b-q6", "qwen/qwen3.5-4b", "qwen/qwen3.5-9b"], "large"),
    (card(12, 32), ["qwen/qwen3.6-35b-a3b-q4", "qwen/qwen3.6-35b-a3b-iq3", "qwen/qwen3.5-9b", "qwen/qwen3.5-4b-q6", "qwen/qwen3.5-4b", "qwen/qwen3.5-9b-q6"], "large"),
    (card(16, 16), ["qwen/qwen3.6-35b-a3b-q4", "qwen/qwen3.6-35b-a3b-iq3", "qwen/qwen3.5-9b-q6", "qwen/qwen3.5-9b"], "large"),
    (card(16, 32), ["qwen/qwen4-35b-a3b", "qwen/qwen3.6-35b-a3b-q4", "qwen/qwen3.6-35b-a3b-iq3", "qwen/qwen3.5-9b-q6", "qwen/qwen3.5-9b"], "split"),
    (card(16, 64), ["qwen/qwen4-35b-a3b", "qwen/qwen3.6-35b-a3b-q4", "qwen/qwen3.6-35b-a3b-iq3", "qwen/qwen3.5-9b-q6", "qwen/qwen3.5-9b"], "split"),
    (card(20, 32), ["qwen/qwen4-35b-a3b", "qwen/qwen3.6-35b-a3b-q4", "qwen/qwen3.6-35b-a3b-iq3", "qwen/qwen3.5-9b-q6"], "split"),
    (card(24, 64), ["qwen/qwen4-35b-a3b", "qwen/qwen3.6-35b-a3b-q4", "qwen/qwen3.8-27b", "qwen/qwen3.6-35b-a3b-iq3", "qwen/qwen3.5-9b-q6"], "gpu"),
    (card(48, 64), ["qwen/qwen4-35b-a3b", "qwen/qwen3.6-35b-a3b-q4", "qwen/qwen3.8-27b"], "gpu"),
    (card(0, 16), ["qwen/qwen3.5-4b", "qwen/qwen3.5-4b-q6", "qwen/qwen3.5-9b"], "large"),
    (card(0, 64), ["qwen/qwen3.5-4b", "qwen/qwen3.5-4b-q6", "qwen/qwen3.5-9b"], "cpu"),       # no card: nothing is marked, the smallest first
])
def test_the_shelf_puts_what_fits_this_pc_first_and_what_does_not_last(hw, first, last_fit):
    from gateway import model_fit
    rows = model_pc.shelf({}, {"hardware": hw})
    assert [r["id"] for r in rows[:len(first)]] == first
    good = lambda r: r["fit"]["code"] == "gpu" or bool(r["fit"].get("well"))        # whole on the card, or its experts in memory
    ranks = [0 if good(r) else model_fit.rank(r["fit"]) for r in rows]
    assert ranks == sorted(ranks) and rows[-1]["fit"]["code"] == last_fit           # best first, worst last
    on_card = [r for r in rows if good(r)]
    assert [r["fit"]["needed"] for r in on_card] == sorted((r["fit"]["needed"] for r in on_card), reverse=True)   # the largest that fits first
    for r in rows:                                                                  # a mixture of experts, when split: those and no other
        assert bool(r["fit"].get("well")) == (r["fit"]["code"] == "split" and model_pc.CATALOGUE[r["id"]]["settings"]["n_cpu_moe"] is not None), r
        assert r["fit"]["words"] == ("Fits the card, with experts in memory" if r["fit"].get("well") else model_fit.WORDS[r["fit"]["code"]])
    assert {r["id"] for r in rows} == set(model_pc.CATALOGUE) and all(r["size"] > 0 and r["window"] for r in rows)
    assert all(r["sees_photos"] == ("photos" in r["for"]) for r in rows)


def test_until_the_pc_has_said_what_it_has_the_shelf_keeps_its_order_and_compares_with_what_runs(tmp_path):
    p = tmp_path / "model-pc.json"
    model_pc.new_token(p)
    v = model_pc.view(p)
    assert [c["id"] for c in v["catalogue"]] == list(model_pc.CATALOGUE) and {c["fit"]["code"] for c in v["catalogue"]} == {"unknown"}
    model_pc.set_models([{"id": "a", "model": GGUF, "mmproj": r"C:\models\qwen\mmproj.gguf"}], p)
    model_pc.sync({"watcher": "7", "files": [{"path": GGUF, "size": 20 * G}, {"path": r"C:\models\qwen\mmproj.gguf", "size": G}]}, p)
    v = model_pc.view(p)
    fits = {c["id"]: c["fit"]["code"] for c in v["catalogue"]}
    assert fits["qwen/qwen3.5-9b"] == "like" and fits["qwen/qwen4-35b-a3b"] == "larger" and [c["id"] for c in v["catalogue"]] == list(model_pc.CATALOGUE)
    assert v["facts"]["a"] == {"size": 21 * G, "fit": {"code": "unknown", "words": "Not known yet", "needed": v["facts"]["a"]["fit"]["needed"]}, "window_mark": ""}
    # With the hardware: the model on the PC is rated with its own window, and the shelf sorts.
    model_pc.sync({"watcher": "8", "files": [{"path": GGUF, "size": 20 * G}], "hardware": CARD16}, p)
    v = model_pc.view(p)
    assert v["facts"]["a"]["fit"]["code"] == "split" and v["facts"]["a"]["size"] == 20 * G      # the picture file is no longer listed
    assert "well" not in v["facts"]["a"]["fit"]                                                 # no experts named in its settings: a dense model
    first = v["catalogue"][0]                                 # 11 Dec: a 35B with its experts in memory, before the 9B whole on the card
    assert first["id"] == "qwen/qwen4-35b-a3b" and first["fit"]["well"] is True and first["fit"]["words"] == "Fits the card, with experts in memory"
    whole = next(c for c in v["catalogue"] if c["fit"]["code"] == "gpu")
    assert whole["id"] == "qwen/qwen3.5-9b-q6" and whole["fit"]["words"] == "Fits the graphics card"
    # The PC's own model, once its settings keep experts in memory, is rated the same way.
    model_pc.set_models([{"id": "a", "model": GGUF, "n_cpu_moe": 25}], p)
    fit = model_pc.view(p)["facts"]["a"]["fit"]
    assert fit["code"] == "split" and fit["well"] is True and fit["words"] == "Fits the card, with experts in memory"
    model_pc.sync({"watcher": "8", "files": []}, p)
    assert model_pc.view(p)["facts"]["a"] == {"size": None, "fit": {"code": "unknown", "words": "Not known yet"}, "window_mark": ""}


def test_a_picture_part_is_asked_for_and_added_under_a_name_of_its_own(tmp_path):
    p = tmp_path / "model-pc.json"
    model_pc.new_token(p)
    mid = "qwen/qwen3.5-9b"
    c = model_pc.CATALOGUE[mid]
    model_pc.ask_download(mid, p)
    want = model_pc.sync({"watcher": "8", "hardware": card(12, 32)}, p)["downloads"]
    assert want == [{"repo": c["repo"], "file": c["model"]["file"], "size": c["model"]["size"]},
                    {"repo": c["repo"], "file": "mmproj-BF16.gguf", "size": c["mmproj"]["size"], "as": "mmproj-Qwen3.5-9B-BF16.gguf"}]
    # A watcher that kept it under the project's own name (one before 8) has not finished it.
    model_pc.sync({"watcher": "7", "downloads": [{"file": c["model"]["file"], "got": c["model"]["size"], "state": "done"},
                                                 {"file": "mmproj-BF16.gguf", "got": c["mmproj"]["size"], "state": "done"}]}, p)
    assert model_pc.view(p)["models"] == [] and model_pc.view(p)["downloads"][0]["state"] == "downloading"
    model_pc.sync({"watcher": "8", "downloads": [{"file": c["model"]["file"], "got": c["model"]["size"], "state": "done"},
                                                 {"file": "mmproj-Qwen3.5-9B-BF16.gguf", "got": c["mmproj"]["size"], "state": "done"}]}, p)
    m = model_pc.view(p)["models"][0]
    assert m["id"] == mid and m["mmproj"] == model_pc.DOWNLOAD_DIR + "\\mmproj-Qwen3.5-9B-BF16.gguf" and m["window"] == 65536 and m["gpu_layers"] == 99


def test_a_dense_model_that_fits_in_part_gets_that_share_of_its_layers_on_the_card():
    c = model_pc.CATALOGUE["qwen/qwen3.8-27b"]
    assert model_pc.settings_for(c, card(24)) == c["settings"] and model_pc.settings_for(c, None) == c["settings"]
    part = model_pc.settings_for(c, card(16))
    assert 0 < part["gpu_layers"] < c["layers"] and {k: v for k, v in part.items() if k != "gpu_layers"} == {k: v for k, v in c["settings"].items() if k != "gpu_layers"}
    assert model_pc.settings_for(c, card(12))["gpu_layers"] < part["gpu_layers"]         # a smaller card: fewer layers on it
    moe = model_pc.CATALOGUE["qwen/qwen3.6-35b-a3b-q4"]
    assert model_pc.settings_for(moe, card(16)) == moe["settings"]                       # experts keep the split they were given
    assert c["settings"]["gpu_layers"] == 99                                             # and the shelf itself is not changed


# ── the first model of a newly linked PC waits for what the PC has (11 Dec) ──

def test_a_newly_linked_pc_is_offered_nothing_until_it_has_said_what_it_has(tmp_path):
    from gateway import model_fit
    p = tmp_path / "model-pc.json"
    assert model_pc.view(p)["first"] is None                                           # not linked: nothing to say
    model_pc.new_token(p, "windows", True)                                             # "also download" was ticked
    v = model_pc.view(p)
    assert v["first"] == {"state": "waiting", "id": None, "wanted": True} and v["downloads"] == []
    # The PC calls, without saying what it has (its reading failed, or an older watcher): nothing is asked for.
    want = model_pc.sync({"watcher": "8"}, p)
    assert want["downloads"] == [] and want["need_hardware"] is True
    at = model_pc.load(model_pc.seen_path(p))["first_at"]
    assert model_pc.view(p, now=at + 10)["first"] == {"state": "waiting", "id": None, "wanted": True}
    model_pc.sync({"watcher": "8"}, p)
    assert model_pc.load(model_pc.seen_path(p))["first_at"] == at                      # counted from its first call
    # It says what it has: the best fit for that card is asked for in the same answer, and only then.
    want = model_pc.sync({"watcher": "8", "hardware": card(16)}, p)
    assert [d["file"] for d in want["downloads"]][0] == model_pc.CATALOGUE["qwen/qwen4-35b-a3b"]["model"]["file"]
    v = model_pc.view(p)
    assert v["first"] is None and [d["id"] for d in v["downloads"]] == ["qwen/qwen4-35b-a3b"]     # no longer a first run
    assert "first" not in model_pc.load(p)                                             # asked once
    model_pc.cancel_download("qwen/qwen4-35b-a3b", p)
    model_pc.sync({"watcher": "8"}, p)
    assert model_pc.view(p)["downloads"] == [] and model_pc.view(p)["first"]["state"] == "ready"   # stopped: offered, not asked for again


def test_without_also_download_the_best_fit_is_offered_and_not_asked_for(tmp_path):
    p = tmp_path / "model-pc.json"
    model_pc.new_token(p, "linux")
    want = model_pc.sync({"watcher": "linux.2", "hardware": card(12, 32), "models_dir": "/home/alex/llama/models"}, p)
    assert want["downloads"] == []
    assert model_pc.view(p)["first"] == {"state": "ready", "id": "qwen/qwen3.6-35b-a3b-q4", "wanted": False}
    model_pc.ask_download("qwen/qwen3.5-4b", p)                                        # the person chose another
    assert model_pc.view(p)["first"] is None


def test_a_pc_that_does_not_say_what_it_has_is_offered_the_smallest_after_the_wait(tmp_path):
    from gateway import model_fit
    p = tmp_path / "model-pc.json"
    model_pc.new_token(p, "windows", True)
    model_pc.sync({"watcher": "7"}, p)
    at = model_pc.load(model_pc.seen_path(p))["first_at"]
    assert model_pc.view(p, now=at + model_fit.FIRST_WAIT - 1)["first"]["state"] == "waiting"
    v = model_pc.view(p, now=at + model_fit.FIRST_WAIT)
    smallest = min(model_pc.CATALOGUE, key=lambda k: model_pc.CATALOGUE[k]["model"]["size"])
    assert v["first"] == {"state": "fallback", "id": smallest, "wanted": True} and smallest == "qwen/qwen3.5-4b"
    assert v["catalogue"][0]["id"] == "qwen/qwen4-35b-a3b"                             # the chooser's own order is as it was
    # A call after the wait asks for nothing by itself: Logos does not guess; the person chooses on the page.
    seen = model_pc.load(model_pc.seen_path(p))
    model_pc.save({**seen, "first_at": at - 500}, model_pc.seen_path(p))
    model_pc.save({**model_pc.load(p), "since": at - 600}, p)
    assert model_pc.sync({"watcher": "7"}, p)["downloads"] == [] and model_pc.load(p)["first"] is True
    assert model_pc.view(p)["first"]["state"] == "fallback"
    # The watcher updated itself and says what it has after all: the best fit is asked for, as was wanted.
    want = model_pc.sync({"watcher": "8", "hardware": card(24)}, p)
    assert model_pc.view(p)["downloads"][0]["id"] == "qwen/qwen4-35b-a3b" and len(want["downloads"]) == 2
    # A report without the figure the answer hangs on (a card whose memory is not known): the smallest, at once.
    q = tmp_path / "q.json"
    model_pc.new_token(q, "windows", True)
    want = model_pc.sync({"watcher": "8", "hardware": {"gpus": [{"name": "Example Graphics"}], "memory": 32 * G}}, q)
    assert want["downloads"] == [] and model_pc.view(q)["first"] == {"state": "fallback", "id": "qwen/qwen3.5-4b", "wanted": True}
    # A PC nothing on the shelf fits: none is offered or asked for.
    r = tmp_path / "r.json"
    model_pc.new_token(r, "windows", True)
    assert model_pc.sync({"watcher": "8", "hardware": card(0, 8)}, r)["downloads"] == []
    assert model_pc.view(r)["first"] == {"state": "none", "id": None, "wanted": False}


@pytest.mark.parametrize("gb, memory, want, how", [
    (0, 16, "qwen/qwen3.5-4b", "cpu"),                    # no card: the smallest, on the processor
    (0, 64, "qwen/qwen3.5-4b", "cpu"),                    # however much memory: a processor is slow, so still the smallest
    # 11 Dec: a mixture of experts runs well with its experts in memory, so it is not passed over for a small model:
    # the largest one the card and the memory that can be spared hold between them.
    (8, 16, "qwen/qwen3.6-35b-a3b-iq3", "experts"),
    (8, 32, "qwen/qwen3.6-35b-a3b-q4", "experts"),
    (12, 16, "qwen/qwen3.6-35b-a3b-iq3", "experts"),
    (12, 32, "qwen/qwen3.6-35b-a3b-q4", "experts"),
    (12, 64, "qwen/qwen4-35b-a3b", "experts"),
    (16, 16, "qwen/qwen3.6-35b-a3b-q4", "experts"),
    (16, 32, "qwen/qwen4-35b-a3b", "experts"),            # four fifths of 32 GB and the card: just
    (16, 64, "qwen/qwen4-35b-a3b", "experts"),            # the owner's PC: the largest, before the 35B it runs
    (24, 16, "qwen/qwen3.6-35b-a3b-q4", "experts"),
    (24, 32, "qwen/qwen4-35b-a3b", "experts"),
    (24, 64, "qwen/qwen4-35b-a3b", "experts"),
    (32, 64, "qwen/qwen4-35b-a3b", "experts"),
    (48, 64, "qwen/qwen4-35b-a3b", "gpu"),                # the largest file of the shelf, whole on a 48 GB card
    (48, 128, "qwen/qwen4-35b-a3b", "gpu"),
])
def test_the_first_model_is_the_best_fit_for_the_card(tmp_path, gb, memory, want, how):
    from gateway import model_fit
    p = tmp_path / "model-pc.json"
    model_pc.new_token(p, "windows", True)
    model_pc.sync({"watcher": "8", "hardware": card(gb, memory)}, p)
    v = model_pc.view(p)
    assert [d["id"] for d in v["downloads"]] == [want]
    row = next(c for c in v["catalogue"] if c["id"] == want)
    assert row["fit"]["code"] == ("split" if how == "experts" else how) and bool(row["fit"].get("well")) == (how == "experts")
    if gb:                                                # nothing that fits the card, whole or with its experts in memory, is larger
        assert all(c["fit"]["needed"] <= row["fit"]["needed"] for c in v["catalogue"] if c["fit"]["code"] == "gpu" or c["fit"].get("well"))
    # It is added as it is rated: its experts kept in memory when that is how it fits, none when the card holds it whole.
    c = model_pc.CATALOGUE[want]
    added = model_pc.settings_for(c, model_fit.hardware(card(gb, memory)))
    assert added["n_cpu_moe"] == (None if how == "gpu" else 99 if 0 < gb < 16 else c["settings"]["n_cpu_moe"])   # under 16 GB: all in memory
    assert (added["n_cpu_moe"] is not None) == (how == "experts")


def test_the_owners_pc_rates_the_35b_it_runs_as_fitting_well_and_a_dense_model_split_as_slower(tmp_path):
    """11 Dec, the owner: his PC runs the 35B mixture of experts (Q4, a 135,168-token window) on a 16 GB card with
    its experts in its 64 GB of memory. It is rated as fitting well and listed with what fits the card, largest
    first; a dense model split the same way is not."""
    from gateway import model_fit
    words = "Fits the card, with experts in memory"
    rows = model_pc.shelf({}, {"hardware": CARD16})
    ids = [r["id"] for r in rows]
    q4 = next(r for r in rows if r["id"] == "qwen/qwen3.6-35b-a3b-q4")
    assert q4["window"] == 135168 and q4["fit"]["code"] == "split" and q4["fit"]["well"] is True and q4["fit"]["words"] == words
    assert model_pc.settings_for(model_pc.CATALOGUE[q4["id"]], model_fit.hardware(CARD16))["n_cpu_moe"] == 25
    # Before every model the card holds whole, and after the one larger mixture of experts this PC also holds.
    assert ids[:4] == ["qwen/qwen4-35b-a3b", "qwen/qwen3.6-35b-a3b-q4", "qwen/qwen3.6-35b-a3b-iq3", "qwen/qwen3.5-9b-q6"]
    assert rows[0]["fit"]["well"] is True and rows[3]["fit"]["code"] == "gpu"
    assert model_fit.first_offer(rows, True, 0) == {"state": "ready", "id": "qwen/qwen4-35b-a3b"}
    dense = next(r for r in rows if r["id"] == "qwen/qwen3.8-27b")                      # smaller than the Q4, and dense: split, it crawls
    assert dense["fit"]["code"] == "split" and "well" not in dense["fit"] and dense["fit"]["words"] == "Fits, partly on the processor: slower"
    assert dense["fit"]["needed"] < q4["fit"]["needed"] and rows[-1] is dense           # after all that fits well
    # The same card with 16 GB of memory: the largest is too large there, and the Q4 is the first and the one offered.
    half = model_pc.shelf({}, {"hardware": {**CARD16, "memory": 16 * G}})
    assert half[0]["id"] == "qwen/qwen3.6-35b-a3b-q4" and half[0]["fit"]["well"] is True and half[-1]["fit"]["code"] == "large"
    assert model_fit.first_offer(half, True, 0)["id"] == "qwen/qwen3.6-35b-a3b-q4"
    # A disk with no room for the larger two: the next that fits is offered.
    full = model_pc.shelf({}, {"hardware": {**CARD16, "disk_free": 20 * G}})
    assert full[0]["fit"].get("no_room") and full[1]["fit"].get("no_room")
    assert model_fit.first_offer(full, True, 0)["id"] == "qwen/qwen3.6-35b-a3b-iq3"
    # A PC that has the model already is offered the next one.
    have = model_pc.shelf({"models": [{"id": "qwen/qwen4-35b-a3b"}]}, {"hardware": CARD16})
    assert model_fit.first_offer(have, True, 0)["id"] == "qwen/qwen3.6-35b-a3b-q4"


def test_a_candidate_on_trial_can_be_downloaded_but_is_not_on_the_shelf_nor_offered_first(tmp_path):
    """14 Dec: a smaller Qwen4 for the testing ground. The PC can be asked for it and it is added with its own
    settings once its files are there, but no household is offered it before the testing ground has measured it."""
    trial = "qwen/qwen4-35b-a3b-iq3"
    c = model_pc.TRIALS[trial]
    assert trial not in model_pc.CATALOGUE and trial in model_pc.catalogue({})
    for hw in (card(8, 32), card(12, 32), card(16, 16), card(16, 32), CARD16, card(24, 64)):
        rows = model_pc.shelf({}, {"hardware": hw})
        assert trial not in {r["id"] for r in rows}
        p = tmp_path / f"first-{id(hw)}.json"
        model_pc.new_token(p, "windows", True)
        model_pc.sync({"watcher": "8", "hardware": hw}, p)
        assert trial not in [d["id"] for d in model_pc.view(p)["downloads"]]
    p = tmp_path / "pc.json"
    model_pc.new_token(p, "windows")
    model_pc.ask_download(trial, p)
    assert [d["id"] for d in model_pc.view(p)["downloads"]] == [trial]
    after = model_pc.sync({"watcher": "8", "hardware": CARD16,
                           "downloads": [{"file": c[k]["file"], "got": c[k]["size"], "state": "done"} for k in ("model", "mmproj")]}, p)
    (m,) = after["models"]
    assert m["id"] == trial and m["model"] == "C:\\llama\\models\\Qwen4-35B-A3B-IQ3_XXS.gguf" and after["downloads"] == []
    assert (m["window"], m["n_cpu_moe"], m["kv_cache"]) == (135168, 14, "q8_0")


SPLIT = "qwen/qwen4-35b-a3b-ud-iq3"


def test_a_model_in_several_files_is_asked_for_part_by_part_and_added_from_its_first_when_all_are_whole(tmp_path):
    """14 Dec: Unsloth's Qwen4 comes in two files, each in a folder of the project. The PC is asked for every part
    (and the picture part), the progress is of all of them together, and the model is added only when each part is
    there with its full size, with llama-server given the first part (llama.cpp loads the rest from beside it)."""
    c = model_pc.TRIALS[SPLIT]
    parts = model_pc.model_parts(c)
    assert len(parts) == 2 and SPLIT not in model_pc.CATALOGUE
    p = tmp_path / "pc.json"
    model_pc.new_token(p, "windows")
    model_pc.ask_download(SPLIT, p)
    want = model_pc.sync({"watcher": "12", "hardware": CARD16}, p)["downloads"]
    assert want == [{"repo": "unsloth/Qwen4-35B-A3B-GGUF", "file": "UD-IQ3_XXS/Qwen4-35B-A3B-UD-IQ3_XXS-00001-of-00002.gguf", "size": 17_214_963_808},
                    {"repo": "unsloth/Qwen4-35B-A3B-GGUF", "file": "UD-IQ3_XXS/Qwen4-35B-A3B-UD-IQ3_XXS-00002-of-00002.gguf", "size": 11_520_258_240},
                    {"repo": "unsloth/Qwen4-35B-A3B-GGUF", "file": "mmproj-BF16.gguf", "size": 902_822_144, "as": "mmproj-unsloth-Qwen4-35B-A3B-BF16.gguf"}]
    first, second = (model_pc._saved(f) for f in parts)
    pic = model_pc._saved(c["mmproj"])
    assert (first, second) == ("Qwen4-35B-A3B-UD-IQ3_XXS-00001-of-00002.gguf", "Qwen4-35B-A3B-UD-IQ3_XXS-00002-of-00002.gguf")

    def report(*files):
        return model_pc.sync({"watcher": "12", "hardware": CARD16, "downloads": [{"file": f, "got": g, "state": st} for f, g, st in files]}, p)

    # The first part whole and the second on its way: the progress counts both, and it is not a model yet.
    after = report((first, parts[0]["size"], "done"), (second, 5 * G, "downloading"), (pic, c["mmproj"]["size"], "done"))
    (d,) = model_pc.view(p)["downloads"]
    assert after["models"] == [] and d["state"] == "downloading"
    assert (d["got"], d["size"]) == (parts[0]["size"] + 5 * G + c["mmproj"]["size"], model_pc.model_size(c) + c["mmproj"]["size"])
    # Every part said done, but one of another size: not the file asked for, and not added.
    after = report((first, parts[0]["size"], "done"), (second, parts[1]["size"] - 1, "done"), (pic, c["mmproj"]["size"], "done"))
    assert after["models"] == [] and model_pc.view(p)["downloads"][0]["state"] == "wrong size"
    # All whole: added from the first part, with the trial's own split of the experts, and no longer asked for.
    after = report((first, parts[0]["size"], "done"), (second, parts[1]["size"], "done"), (pic, c["mmproj"]["size"], "done"))
    (m,) = after["models"]
    assert m["id"] == SPLIT and m["model"] == "C:\\llama\\models\\" + first and after["downloads"] == []
    assert m["mmproj"] == "C:\\llama\\models\\" + pic
    assert (m["window"], m["n_cpu_moe"], m["kv_cache"], m["gpu_layers"]) == (135168, 18, "q8_0", 99)


def test_a_split_models_parts_are_one_row_in_the_pcs_files_with_the_size_of_all(tmp_path):
    a = "C:\\llama\\models\\Model-E-UD-Q3-0000{}-of-00002.gguf"
    files = [{"path": a.format(1), "size": 3 * G}, {"path": a.format(2), "size": 2 * G},
             {"path": "C:\\llama\\models\\Lonely-00002-of-00003.gguf", "size": G},      # a later part without its first
             {"path": "C:\\llama\\models\\Half-00001-of-00003.gguf", "size": G},          # one of its two others missing
             {"path": "C:\\llama\\models\\Half-00003-of-00003.gguf", "size": G},
             {"path": "C:\\llama\\models\\Whole.gguf", "size": 4 * G}]
    rows = model_pc.group_parts(files)
    assert rows == [{"path": a.format(1), "size": 5 * G, "parts": 2, "missing": 0},
                    {"path": "C:\\llama\\models\\Half-00001-of-00003.gguf", "size": 2 * G, "parts": 3, "missing": 1},
                    {"path": "C:\\llama\\models\\Whole.gguf", "size": 4 * G},
                    {"path": "C:\\llama\\models\\Lonely-00002-of-00003.gguf", "size": G}]
    # The view and the facts of a model on the list go by the whole model, not its first part.
    p = tmp_path / "pc.json"
    model_pc.new_token(p, "windows")
    model_pc.put_model({"id": "example/e", "model": a.format(1), "n_cpu_moe": 10}, p)
    model_pc.sync({"watcher": "12", "hardware": CARD16, "files": files}, p)
    v = model_pc.view(p)
    assert v["files"] == rows and v["facts"]["example/e"]["size"] == 5 * G


def test_the_watcher_fetches_a_part_from_its_folder_and_keeps_it_under_its_own_name():
    ps = WATCH.read_text()
    sync = ps.split("function Sync-Downloads")[1].split("\n}\n")[0]
    assert "$leaf = ($file -split '/')[-1]" in sync and "$kept = $leaf" in sync
    assert "'^([A-Za-z0-9][A-Za-z0-9._\\-]{0,95}/){0,2}[A-Za-z0-9][A-Za-z0-9._\\-]{0,150}\\.gguf$'" in sync
    assert "https://huggingface.co/$repo/resolve/main/$file" in sync                     # the address keeps the folder
    assert "if ($have -ne $size) { $done = 'wrong size' }" in sync                       # done only at its size
    assert "PSDrive.Free -lt ($ahead + $size - $got + 2GB)" in sync                      # room for the parts together


def test_two_cards_are_rated_by_the_larger_one(tmp_path):
    p = tmp_path / "model-pc.json"
    model_pc.new_token(p, "windows", True)
    two = {**card(24), "gpus": [{"name": "Example card", "memory": 24 * G}, {"name": "Example card", "memory": 12 * G}]}
    model_pc.sync({"watcher": "8", "hardware": two}, p)
    assert [d["id"] for d in model_pc.view(p)["downloads"]] == ["qwen/qwen4-35b-a3b"]     # 24 GB and 64 of memory: its experts in memory
    # Were the two added up (36 GB), the 35B Q4 would count as whole on the card: it does not.
    q4 = next(c for c in model_pc.view(p)["catalogue"] if c["id"] == "qwen/qwen3.6-35b-a3b-q4")
    assert q4["fit"]["code"] == "split" and q4["fit"]["well"] is True


def test_a_mixture_of_experts_that_fits_the_card_whole_keeps_no_experts_on_the_processor():
    moe = model_pc.CATALOGUE["qwen/qwen3.6-35b-a3b-q4"]
    assert moe["settings"]["n_cpu_moe"] == 25
    assert model_pc.settings_for(moe, card(24)) == moe["settings"]                      # partly on the processor: its own split
    assert model_pc.settings_for(moe, card(32)) == {**moe["settings"], "n_cpu_moe": None}
    assert model_pc.settings_for(moe, card(12))["n_cpu_moe"] == 99                      # a smaller card: every expert in memory
    assert model_pc.settings_for(moe, card(16)) == moe["settings"]
    big = model_pc.CATALOGUE["qwen/qwen4-35b-a3b"]
    assert model_pc.settings_for(big, card(32))["n_cpu_moe"] == 25 and model_pc.settings_for(big, card(48))["n_cpu_moe"] is None
    assert model_pc.settings_for(moe, None) == moe["settings"] and moe["settings"]["n_cpu_moe"] == 25   # not known: as kept


def test_a_new_token_forgets_what_the_machine_had(tmp_path):
    """Set up again may be another computer: the first model is never chosen for the one linked before."""
    p = tmp_path / "model-pc.json"
    model_pc.new_token(p)
    model_pc.sync({"watcher": "8", "hardware": card(48)}, p)
    assert model_pc.view(p)["first"]["id"] == "qwen/qwen4-35b-a3b"
    model_pc.new_token(p, None, True)
    v = model_pc.view(p)
    assert v["hardware"] is None and v["first"] == {"state": "waiting", "id": None, "wanted": True}
    assert model_pc.sync({"watcher": "8"}, p)["need_hardware"] is True                 # the watcher says it again
    model_pc.unlink(p)
    assert "first" not in model_pc.load(p) and model_pc.view(p)["first"] is None


def test_neither_set_up_script_fetches_a_model():
    """The model is chosen by Logos once the PC has said what it has: the set-up scripts download none."""
    for name in ("logos-pc-setup.ps1", "logos-linux-setup.sh"):
        text = (REPO / "infra/gpu-pc" / name).read_text()
        assert "huggingface" not in text.lower() and "Model files (.gguf) are not downloaded here" in text, name
        assert not re.search(r"\.gguf['\"]?\s*(-OutFile|-o )|resolve/main", text), name


# ── the status call, the notice switch and the notices (12 Dec, watcher 9 / linux.3) ──────────────

def test_the_status_call_is_read_only_and_needs_the_token(tmp_path, monkeypatch):
    role = {"v": "admin"}

    async def flow():
        app = _app(tmp_path, monkeypatch, role)
        async with TestClient(TestServer(app)) as c:
            c.session.cookie_jar.update_cookies({"csrf_token": "t"})
            token = (await (await c.post("/api/v2/models/pc/link", headers={"X-CSRF-Token": "t"})).json())["token"]
            seen = tmp_path / "model-pc-seen.json"
            assert not seen.exists()
            before = model_pc.view(tmp_path / "model-pc.json")["heard"]
            assert (await c.get(model_pc.STATUS_PATH)).status == 404
            assert (await c.get(model_pc.STATUS_PATH, headers={"Authorization": "Bearer wrong"})).status == 404
            r = await c.get(model_pc.STATUS_PATH, headers={"Authorization": f"Bearer {token}"})
            assert r.status == 200
            got = await r.json()
            assert got["heard"] is False and got["done"] is False and got["watcher"].startswith("started, but")
            assert set(got) == {"heard", "done", "pc", "watcher", "model"}
            assert not seen.exists()                                  # asking never writes what the PC reported
            assert model_pc.view(tmp_path / "model-pc.json")["heard"] == before
    asyncio.run(flow())


def test_the_status_path_is_open_without_a_session_like_the_sync():
    assert model_pc.STATUS_PATH in middleware._PUBLIC_PATHS


def test_hardware_words():
    from gateway import model_fit
    assert model_pc.hardware_words(None) == ""
    assert model_pc.hardware_words(model_fit.hardware(CARD16)) == "Example Graphics 16 with 16 GB, 64 GB of memory, 400 GB free for models"
    assert model_pc.hardware_words(model_fit.hardware({"gpus": [{"name": "Example Graphics"}], "memory": 32 * G})) == \
        "Example Graphics (its memory is not known), 32 GB of memory"
    assert model_pc.hardware_words(model_fit.hardware(card(0, 8))).startswith("no graphics card, 8 GB of memory")


def _words(p):
    return model_pc.status(p)["model"]


def test_the_status_words(tmp_path):
    from gateway import model_fit
    mid = "qwen/qwen3.5-9b"
    name = model_pc.CATALOGUE[mid]["name"]
    # waiting: linked, nothing said
    p = tmp_path / "a.json"
    model_pc.new_token(p, "windows", False)
    assert _words(p) == "Logos is waiting for the watcher to say what this PC has."
    assert model_pc.status(p)["done"] is False
    # the PC has said: a suggestion, and the status is done
    model_pc.sync({"watcher": "9", "hardware": CARD16}, p)
    st = model_pc.status(p)
    assert st["done"] is True and st["heard"] is True and st["watcher"] == "running: Logos has heard from it."
    assert st["pc"] == "Example Graphics 16 with 16 GB, 64 GB of memory, 400 GB free for models"
    assert re.fullmatch(r"Logos suggests .+ \(\d+\.\d GB\) for this PC: press Download on the Logos page\.", st["model"]), st["model"]
    # asked: downloading, paused, no room, done, wrong
    q = tmp_path / "b.json"
    model_pc.new_token(q)
    model_pc.ask_download(mid, q)
    c = model_pc.CATALOGUE[mid]
    parts = [c["model"]] + ([c["mmproj"]] if c.get("mmproj") else [])
    def report(state, got=3 * G // 2, game=""):
        files = [model_pc._saved(f) for f in parts]
        model_pc.sync({"watcher": "9", "hardware": CARD16, "paused_for": game,
                       "downloads": [{"file": f, "got": got, "state": state} for f in files]}, q)
        return _words(q)
    size = f"{sum(f['size'] for f in parts) / G:.1f} GB"
    assert re.fullmatch(rf"Logos chose {name} \({size}\) for this PC\. It is downloading now: \d\.\d of {size}\.", report("downloading"))
    assert report("paused", game="examplegame") == f"Logos chose {name} ({size}) for this PC. It waits while examplegame runs."
    assert report("no room") == f"Logos chose {name} ({size}), but the disk has no room for it."
    assert report("wrong size") == f"Logos chose {name}, but its download went wrong: see the Logos page."
    # a model already there
    r = tmp_path / "c.json"
    model_pc.new_token(r)
    model_pc.put_model({"id": "example/model", "model": GGUF}, r)
    assert _words(r) == "Logos already has a model for this PC: example/model."
    # nothing fits, and a card whose memory is not known
    n = tmp_path / "d.json"
    model_pc.new_token(n)
    model_pc.sync({"watcher": "9", "hardware": card(0, 4)}, n)
    assert _words(n) == "None of the models Logos offers fits this PC: find one on the Logos page."
    f = tmp_path / "e.json"
    model_pc.new_token(f)
    model_pc.sync({"watcher": "9", "hardware": {"gpus": [{"name": "Example Graphics"}], "memory": 32 * G}}, f)
    assert _words(f).startswith("Logos could not tell what this PC has, so it suggests the smallest: ")
    # control characters in a name never reach the answer
    assert "\n" not in model_pc._words("a\nb\x07c") and len(model_pc._words("x" * 500)) == 200


def test_the_notice_switch_reaches_the_watcher_and_restarts_nothing(tmp_path, monkeypatch):
    p = tmp_path / "model-pc.json"
    model_pc.new_token(p)
    model_pc.put_model({"id": "a", "model": GGUF}, p)
    assert model_pc.sync({"watcher": "9"}, p)["notify"] is True and model_pc.view(p)["notify"] is True
    rev = model_pc.sync({"watcher": "9"}, p)["revision"]
    model_pc.set_notify(False, p)
    got = model_pc.sync({"watcher": "9"}, p)
    assert got["notify"] is False and got["revision"] == rev and got["restart"] == 0     # nothing is rewritten or restarted
    assert model_pc.view(p)["notify"] is False and model_pc.view(p)["models"][0]["id"] == "a"
    model_pc.set_notify(True, p)
    assert model_pc.sync({"watcher": "9"}, p)["notify"] is True
    # Why a notice failed: kept without control characters, cut to 160.
    model_pc.sync({"watcher": "9", "notice_error": "no\nway\x07" + "x" * 300}, p)
    err = model_pc.view(p)["notice_error"]
    assert err.startswith("noway") and len(err) == 160 and "\n" not in err
    # Why the watcher could not repair its own task (watcher 11): the same, cut to 300, and gone when it says nothing.
    model_pc.sync({"watcher": "11", "task_error": "no\nway\x07" + "y" * 400}, p)
    err = model_pc.view(p)["task_error"]
    assert err.startswith("noway") and len(err) == 300 and "\n" not in err
    model_pc.sync({"watcher": "11", "task_error": ""}, p)
    assert model_pc.view(p)["task_error"] == ""
    role = {"v": "admin"}

    async def flow():
        async with TestClient(TestServer(_app(tmp_path / "x", monkeypatch, role))) as c:
            c.session.cookie_jar.update_cookies({"csrf_token": "t"})
            h = {"X-CSRF-Token": "t"}
            await c.post("/api/v2/models/pc/link", headers=h)
            r = await c.post("/api/v2/models/pc/notify", json={"on": "no"}, headers=h)
            assert r.status == 400 and (await r.json())["error"] == "On or off."
            assert (await c.post("/api/v2/models/pc/notify", headers=h)).status == 400
            r = await c.post("/api/v2/models/pc/notify", json={"on": False}, headers=h)
            assert r.status == 200 and (await r.json())["notify"] is False
            assert (await (await c.post("/api/v2/models/pc/notify", json={"on": True}, headers=h)).json())["notify"] is True
            role["v"] = "user"
            assert (await c.post("/api/v2/models/pc/notify", json={"on": False}, headers=h)).status == 403
    (tmp_path / "x").mkdir()
    asyncio.run(flow())


def test_the_watcher_shows_notices_only_on_changes_and_never_waits():
    ps = WATCH.read_text()
    shown = ps.split("function Show-Notice")[1].split("\n}\n")[0]
    for need in ("ContentType = WindowsRuntime", "SessionId -eq 0", "SecurityElement]::Escape", "ShowBalloonTip"):
        assert need in shown, need
    assert "Start-Sleep" not in shown
    loop = ps.split("while ($true) {")[1]
    assert loop.index("Show-Notice 'The model is paused'") > loop.index('Stop-Model "$($game.Name) is running"')
    assert "$off -and $script:Told -and $started" in loop and "$started = Start-Model" in loop
    sync = ps.split("function Sync-Logos")[1].split("\n}\n")[0]
    assert "$want.notify -ne $false" in sync and "notice_error = [string]$script:NoticeError" in sync


@pytest.mark.parametrize("name", ["logos-gpu-watch.ps1", "logos-pc-setup.ps1"])
def test_the_powershell_files_are_ascii_outside_comments(name):
    """Windows PowerShell 5.1 reads a file without a byte order mark as ANSI: a stray character in a string arrives garbled."""
    for n, line in enumerate((WATCH.parent / name).read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip().startswith("#"):
            assert line.isascii(), f"{name}:{n}: {line!r}"


def test_the_setup_summary():
    setup = (WATCH.parent / "logos-pc-setup.ps1").read_text()
    for need in ("/api/v2/model-pc/status", "What was installed", "This PC has:", "The watcher:", "The model:",
                 "Next: go back to the Logos page"):
        assert need in setup, need
    poll = setup.split("function Get-Status {")[1].split("\n}\n")[0]
    assert "/api/v2/model-pc/status" in poll and "catch { return $null }" in poll
    assert "config.yaml" not in setup.split("param(")[1]


@pytest.mark.skipif(not shutil.which("pwsh"), reason="no PowerShell here")
@pytest.mark.parametrize("name", ["logos-gpu-watch.ps1", "logos-pc-setup.ps1"])
def test_both_ps1_files_parse(name):
    path = str(WATCH.parent / name).replace("'", "''")       # -Command takes no arguments after it: the path goes in the code
    code = (f"$e=$null; [void][System.Management.Automation.Language.Parser]::ParseFile('{path}',[ref]$null,[ref]$e); "
            "if ($e.Count) { $e[0].Message; exit 1 }")
    r = subprocess.run(["pwsh", "-NoProfile", "-Command", code], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr


# ── the window the household's agents need (11 Dec) ─────────────────────────

def _need(fixed=50_000):
    from gateway import model_fit
    return {**model_fit.window_need(fixed), "agent": "gary"}


def test_a_shelf_with_a_need_marks_the_small_windows_and_puts_them_after_the_rest():
    need = _need()
    rows = model_pc.shelf({}, {"hardware": {"gpus": [{"name": "x", "memory": 24 * G}], "memory": 64 * G, "disk_free": 900 * G, "threads": 8}}, need)
    assert {r["id"]: r["window_mark"] for r in rows} == {r["id"]: ("small" if r["window"] < need["window_min"] else "ok" if r["window"] >= need["window_comfortable"] else "tight") for r in rows}
    marks = [r["window_mark"] == "small" for r in rows]
    assert marks == sorted(marks)                                       # none too small comes after one that is
    assert any(marks) is False or marks[-1] is True
    assert all(r["window_mark"] == "" for r in model_pc.shelf({}, {}))      # no figure: no mark, the order kept


def test_the_pcs_own_models_are_marked_and_a_view_without_a_need_is_as_before(tmp_path):
    p = tmp_path / "model-pc.json"
    model_pc.new_token(p)
    model_pc.set_models([{"id": "a", "model": GGUF, "window": 65536}, {"id": "b", "model": GGUF.replace("Model", "Other"), "window": 135168}], p)
    plain = model_pc.view(p)
    assert plain["need"] is None and {f["window_mark"] for f in plain["facts"].values()} == {""}
    v = model_pc.view(p, None, _need())
    assert v["need"]["window_min"] == _need()["window_min"] and v["need"]["agent"] == "gary"
    assert (v["facts"]["a"]["window_mark"], v["facts"]["b"]["window_mark"]) == ("small", "ok")
    assert {c["id"] for c in v["catalogue"]} == {c["id"] for c in plain["catalogue"]}


def test_a_found_file_is_rated_and_added_with_the_window_the_agents_need(tmp_path):
    from gateway import model_browse
    p = tmp_path / "model-pc.json"
    model_pc.new_token(p)
    found = {"repo": "someone/model-GGUF", "models": [{"file": "m-Q4_K_M.gguf", "size": 4 * G, "quant": "Q4_K_M"}]}
    need = _need(54_000)
    plain = model_pc.rated_files(json.loads(json.dumps(found)), model_pc.load(p), model_pc.load(model_pc.seen_path(p)))
    raised = model_pc.rated_files(json.loads(json.dumps(found)), model_pc.load(p), model_pc.load(model_pc.seen_path(p)), {**need, "window_min": 200_000})
    assert "raised" not in plain and raised["raised"] is True and raised["window"] == 200_000
    mid = model_pc.add_found(found, "m-Q4_K_M.gguf", False, p, {**need, "window_min": 200_000})
    assert model_pc.load(p)["found"][mid]["settings"]["window"] == 200_000
    other = model_pc.add_found({**found, "repo": "someone/other-GGUF"}, "m-Q4_K_M.gguf", False, p)
    assert model_pc.load(p)["found"][other]["settings"]["window"] == 135168


def test_the_first_download_is_one_whose_window_is_big_enough(tmp_path):
    from gateway import model_fit
    p = tmp_path / "model-pc.json"
    model_pc.new_token(p, "windows", True)
    hw = {"gpus": [{"name": "x", "memory": 24 * G}], "memory": 64 * G, "disk_free": 900 * G, "threads": 8}
    ids = [r["id"] for r in model_pc.shelf({}, {"hardware": hw})]
    big = model_fit.window_need(50_000)
    none_fit = {**big, "window_min": 10 ** 7, "window_comfortable": 10 ** 7}
    out = model_pc.first_offer(model_pc.load(p), {"hardware": hw, "first_at": 100, "at": 100}, 100, none_fit)
    assert out["state"] == "ready" and out["small"] is True and out["id"] in ids
    out = model_pc.first_offer(model_pc.load(p), {"hardware": hw, "first_at": 100, "at": 100}, 100, big)
    assert out["state"] == "ready" and "small" not in out
    model_pc.sync({"watcher": "8", "hardware": hw, "files": []}, p, big)
    assert model_pc.load(p)["downloads"] == [out["id"]]


def _task_definition(name):
    text = (WATCH.parent / name).read_text()
    block = text.split("# BEGIN task definition\n")[1].split("# END task definition")[0]
    return [line.strip() for line in block.splitlines() if line.strip()]


def test_the_task_is_defined_the_same_in_setup_and_watcher():
    """Version 10: both files hold the same lines, so the watcher can repair a task that the old setup made."""
    setup, watch = _task_definition("logos-pc-setup.ps1"), _task_definition("logos-gpu-watch.ps1")
    assert setup == watch
    text = "\n".join(setup)
    for need in ("-AtLogOn", "-Once", "-RepetitionInterval (New-TimeSpan -Minutes 5)", "-ExecutionTimeLimit ([TimeSpan]::Zero)",
                 "-MultipleInstances Parallel", "-ErrorAction Stop", "-AllowStartIfOnBatteries", "-DontStopIfGoingOnBatteries", "-RestartCount 3",
                 "-RestartInterval (New-TimeSpan -Minutes 1)", "-WindowStyle Hidden", "-RunLevel Limited", "Register-ScheduledTask", "-Force"):
        assert need in text, need
    assert "/SC ONLOGON" not in (WATCH.parent / "logos-pc-setup.ps1").read_text()      # no 72-hour task any more


def test_the_watcher_survives_a_failed_pass_and_logs_its_end():
    ps = WATCH.read_text()
    loop = ps.split("while ($true) {")[-1]
    assert loop.lstrip().startswith("try {") and 'Say "pass failed: $msg"' in loop and "ScriptLineNumber" in loop
    assert "-ge 60" in loop and "Start-Sleep -Seconds 10" in loop.split("} catch {")[-1]   # the sleep is outside the try
    assert "trap {" in ps and "watcher stopping:" in ps and "PowerShell.Exiting" in ps
    assert 'try { Repair-Task } catch {' in ps and 'Say "task not repaired:' in ps and "task repaired: runs every 5 minutes, no time limit" in ps


def test_the_linux_watcher_loop_survives_a_failed_pass_and_systemd_restarts_it():
    py = (WATCH.parent / "logos-gpu-watch.py").read_text()
    assert "say('pass failed: %s' % msg)" in py
    assert "Restart=always" in (WATCH.parent / "logos-linux-setup.sh").read_text()


def test_watcher_11_is_honest_about_its_task_and_replaces_a_stuck_copy():
    """The PowerShell is not run here: these hold the shape of version 11."""
    ps = WATCH.read_text()
    repair = ps.split("function Repair-Task")[1].split("\n}\n")[0]
    assert "-ErrorAction Stop | Out-Null" in repair and "MultipleInstances -eq 'Parallel'" in repair
    assert "task_error = [string]$script:TaskNote" in ps.split("function Sync-Logos")[1].split("\n}\n")[0]
    assert "$script:TaskNote = $note.Substring(0, [Math]::Min(300, $note.Length))" in ps and "task not repaired:" in ps
    stuck = ps.split("function Stop-StuckWatcher")[1].split("\n}\n")[0]
    assert "if (-not $last) { return $false }" in stuck and "-lt $StuckAfter" in stuck and "Stop-Process -Id" in stuck
    assert "$_.ProcessId -ne $PID" in stuck and "replaced a stuck watcher" in stuck
    assert re.search(r"\$StuckAfter\s*=\s*180", ps)
    for line in ps.splitlines():                                    # no WMI call without a time limit
        if "Get-CimInstance" in line or "Invoke-CimMethod" in line:
            assert "-OperationTimeoutSec 15" in line, line
    loop = ps.split("while ($true) {")[-1]
    for step in ("find-game", "downloads", "sync", "model", "update"):
        assert f"Set-Step '{step}'" in loop, step
    assert "Write-Alive" in loop and "slow pass:" in loop and "-gt 30" in loop


def test_thinking_levels_name_only_models_not_set_to_default(tmp_path):
    p = tmp_path / "model-pc.json"
    assert model_pc.thinking_levels(p) == {}                       # no settings yet
    p.write_text(json.dumps({"models": [{"id": "qwen/a", "thinking": "default"}, {"id": "qwen/a-low", "thinking": "low"},
                                       {"id": "qwen/b", "thinking": "off"}, {"id": "qwen/c"}, {"id": "odd", "thinking": "lots"}]}))
    assert model_pc.thinking_levels(p) == {"qwen/a-low": "low", "qwen/b": "off"}


# ── the computer Logos itself runs on (22 Dec) ───────────────────────────────────────────────────────────────────

def test_the_computer_logos_is_on_is_rated_as_a_linked_pc_would_be():
    """What it has and the shelf's best fit for it, with no PC linked: the same rating as for a PC that reported it."""
    v = model_pc.here_view(None, CARD16)
    assert v["known"] and v["hardware"]["gpus"][0]["name"] == "Example Graphics 16" and v["first"]["state"] == "ready"
    seen = {"hardware": CARD16}
    assert v["first"]["id"] == model_pc.model_fit.first_offer(model_pc.shelf({}, seen), True, None)["id"] == v["model"]["id"]
    assert v["model"]["fit"]["code"] in ("gpu", "split") and v["model"]["name"]


def test_a_computer_nothing_fits_and_one_that_cannot_be_read():
    small = model_pc.here_view(None, {"gpus": [], "memory": 8 * G, "disk_free": 50 * G})
    assert small["known"] and small["first"] == {"state": "none", "id": None} and small["model"] is None
    assert model_pc.here_view(None, None) == {"known": False}                               # not read (not Linux)
    assert model_pc.here_view(None, {"gpus": [{"name": "Example"}]}) == {"known": False}     # its memory is not known
    # a card whose own memory is not known: nothing is said, never a guess
    assert model_pc.here_view(None, {"gpus": [{"name": "Example"}], "memory": 32 * G, "disk_free": 100 * G}) == {"known": False}


def test_this_computers_hardware_is_read_with_the_linux_watchers_own_reading(monkeypatch):
    monkeypatch.setattr(model_pc, "_host", {})
    monkeypatch.setattr(model_pc.sys, "platform", "linux")
    hw = model_pc.host_hardware(now=100.0)
    assert isinstance(hw, dict) and isinstance(hw.get("gpus"), list) and hw.get("memory", 0) > 0
    assert set(hw) <= {"gpus", "memory", "disk_free", "threads"}                      # names and sizes only
    monkeypatch.setattr(model_pc, "SCRIPT_DIR", model_pc.Path("/nonexistent"))
    assert model_pc.host_hardware(now=120.0) is hw                                          # kept a minute
    assert model_pc.host_hardware(now=200.0) is None                                        # the watcher file is not there: not read
    monkeypatch.setattr(model_pc, "_host", {})
    monkeypatch.setattr(model_pc.sys, "platform", "darwin")
    assert model_pc.host_hardware(now=1.0) is None
