"""Finding a model on huggingface.co and asking the PC for it (gateway/model_browse.py, model_pc.add_found; 11 Dec)."""
import asyncio

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import dashboard_api
from gateway import model_browse as mb
from gateway import model_pc as pc

TREE = [{"type": "file", "path": ".gitattributes", "size": 3083},
        {"type": "file", "path": "Tiny-4B-Q4_K_M.gguf", "size": 5, "lfs": {"size": 2_500_000_000}},
        {"type": "file", "path": "Tiny-4B-UD-IQ3_XXS.gguf", "size": 1_700_000_000},
        {"type": "file", "path": "Tiny-4B-Q8_0-00001-of-00002.gguf", "size": 4_000_000_000},
        {"type": "file", "path": "mmproj-Tiny-4B-Q8_0.gguf", "size": 600_000_000},
        {"type": "file", "path": "mmproj-Tiny-4B-BF16.gguf", "size": 900_000_000},
        {"type": "directory", "path": "extra", "size": 0},
        {"type": "file", "path": "sub/Other.gguf", "size": 1}]


def test_search_asks_for_gguf_projects_and_keeps_only_well_formed_names():
    asked = []
    def get(url):
        asked.append(url)
        return [{"id": "unsloth/Tiny-4B-GGUF", "downloads": 1200, "likes": 3, "pipeline_tag": "image-text-to-text"},
                {"id": "not a repo", "downloads": 9}, {"id": "a/b", "downloads": None}]
    got = mb.search("  tiny   4b ", get)
    assert asked == ["https://huggingface.co/api/models?search=tiny%204b&filter=gguf&sort=downloads&direction=-1&limit=20"]
    assert got == [{"repo": "unsloth/Tiny-4B-GGUF", "downloads": 1200, "likes": 3, "sees_photos": True},
                   {"repo": "a/b", "downloads": 0, "likes": 0, "sees_photos": False}]
    assert mb.search("", get) == [] and len(asked) == 1               # nothing typed: nothing asked


def test_a_projects_files_are_models_by_size_and_picture_parts():
    found = mb.files("unsloth/Tiny-4B-GGUF", lambda url: TREE)
    assert [(m["file"], m["quant"], m["size"], m["in_parts"]) for m in found["models"]] == [
        ("Tiny-4B-UD-IQ3_XXS.gguf", "UD-IQ3_XXS", 1_700_000_000, False),
        ("Tiny-4B-Q4_K_M.gguf", "Q4_K_M", 2_500_000_000, False),               # the stored file's size, not the pointer's
        ("Tiny-4B-Q8_0-00001-of-00002.gguf", "Q8_0", 4_000_000_000, True)]
    assert [p["file"] for p in found["pictures"]] == ["mmproj-Tiny-4B-Q8_0.gguf", "mmproj-Tiny-4B-BF16.gguf"]
    assert mb.picture_for(found)["file"] == "mmproj-Tiny-4B-BF16.gguf"
    assert mb.model_id("unsloth/Tiny-4B-GGUF", "Tiny-4B-Q4_K_M.gguf") == "hf/tiny-4b-q4_k_m"
    with pytest.raises(ValueError):
        mb.files("../etc/passwd", lambda url: [])


def test_a_found_model_is_asked_of_the_pc_and_becomes_a_model_when_its_files_are_there(tmp_path):
    path = tmp_path / "model-pc.json"
    found = mb.files("unsloth/Tiny-4B-GGUF", lambda url: TREE)
    with pytest.raises(ValueError, match="Link the PC"):
        pc.add_found(found, "Tiny-4B-Q4_K_M.gguf", True, path)
    pc.new_token(path)
    pc.put_model({"id": "qwen/now", "model": "C:\\llama\\models\\now.gguf", "window": 65536, "n_cpu_moe": 7}, path)
    with pytest.raises(ValueError, match="several files"):
        pc.add_found(found, "Tiny-4B-Q8_0-00001-of-00002.gguf", True, path)
    with pytest.raises(ValueError, match="not in the project"):
        pc.add_found(found, "Nope.gguf", True, path)
    mid = pc.add_found(found, "Tiny-4B-Q4_K_M.gguf", True, path)
    assert mid == "hf/tiny-4b-q4_k_m"
    conf = pc.load(path)
    assert conf["downloads"] == [mid]
    # What the PC is asked for: the project, both files, the sizes Logos read itself.
    assert pc._wanted_files(conf["downloads"], pc.catalogue(conf)) == [
        {"repo": "unsloth/Tiny-4B-GGUF", "file": "Tiny-4B-Q4_K_M.gguf", "size": 2_500_000_000},
        {"repo": "unsloth/Tiny-4B-GGUF", "file": "mmproj-Tiny-4B-BF16.gguf", "size": 900_000_000}]
    v = pc.view(path)
    assert [(d["id"], d["size"], d["state"]) for d in v["downloads"]] == [(mid, 3_400_000_000, "asked")]
    # Both files there: it is a model, with the first model's settings, and no longer asked for.
    report = {"downloads": [{"file": "Tiny-4B-Q4_K_M.gguf", "got": 2_500_000_000, "state": "done"}, {"file": "mmproj-Tiny-4B-BF16.gguf", "got": 900_000_000, "state": "done"}]}
    pc._finish_downloads(conf, report, path)
    conf = pc.load(path)
    new = next(m for m in conf["models"] if m["id"] == mid)
    assert conf["downloads"] == [] and new["model"] == "C:\\llama\\models\\Tiny-4B-Q4_K_M.gguf"
    assert new["mmproj"] == "C:\\llama\\models\\mmproj-Tiny-4B-BF16.gguf" and (new["window"], new["n_cpu_moe"]) == (65536, 7)
    # Logos's own two are still offered, and cannot be displaced by a found one.
    assert set(pc.CATALOGUE) <= set(pc.catalogue(conf))


def test_one_answered_question_shows_the_words_the_time_and_the_speed():
    out = {"model": "example/model-a", "choices": [{"message": {"content": "  Hello, everyone.  "}}], "timings": {"predicted_per_second": 41.26}}
    assert pc.try_result(out, 3.44) == {"ok": True, "model": "example/model-a", "answer": "Hello, everyone.", "seconds": 3.4, "tokens_per_s": 41.3}
    assert pc.try_result({"choices": []}, 1)["answer"] == "" and pc.try_result({"choices": []}, 1)["tokens_per_s"] is None


# ── choosing without a name (11 Dec): huggingface.co's own lists, and how a project's files fit this PC ──────

G = 2 ** 30


def hf(lists):
    """A stand-in for huggingface.co's list: {author: rows}; an author not named does not answer."""
    asked = []

    def get(url):
        asked.append(url)
        author = url.split("author=")[1].split("&")[0] if "author=" in url else ""
        if "author=" not in url:                                   # one project, asked for alone
            repo = url.split("/api/models/")[1]
            if repo == "gone/Away-GGUF":
                raise mb.Unreachable("no")
            return {"id": repo, "downloads": 77}
        if author not in lists:
            raise mb.Unreachable("no")
        return lists[author]
    return get, asked


ROWS = {
    "unsloth": [{"id": "unsloth/Big-35B-A3B-GGUF", "downloads": 900, "pipeline_tag": "image-text-to-text"},
                {"id": "unsloth/Paint-Image-GGUF", "downloads": 800, "pipeline_tag": "text-to-image"},       # not a model that chats
                {"id": "unsloth/Small-4B-GGUF", "downloads": 300, "pipeline_tag": "text-generation"},
                {"id": "unsloth/Mid-9B-GGUF", "downloads": 200, "pipeline_tag": None},
                {"id": "not a repo", "downloads": 9999}, "x"],
    "bartowski": [{"id": "bartowski/Big-35B-A3B-GGUF", "downloads": 500, "pipeline_tag": "image-text-to-text"},   # the same model again
                  {"id": "bartowski/Edge-E2B-it-GGUF", "downloads": 400, "pipeline_tag": "image-text-to-text"}],
}


@pytest.fixture(autouse=True)
def nothing_kept():
    mb._kept.clear()
    yield
    mb._kept.clear()


def test_the_lists_come_from_a_few_accounts_keep_chat_models_and_are_kept_for_an_hour():
    get, asked = hf(ROWS)
    clock = [1000.0]
    got = mb.browse("everyday", get, lambda: clock[0])
    assert sorted(asked) == sorted(f"https://huggingface.co/api/models?author={a}&filter=gguf&sort=downloads&direction=-1&limit=100" for a in mb.SOURCES)
    assert [r["repo"] for r in got] == ["unsloth/Big-35B-A3B-GGUF", "bartowski/Edge-E2B-it-GGUF", "unsloth/Small-4B-GGUF", "unsloth/Mid-9B-GGUF"]
    assert got[0] == {"repo": "unsloth/Big-35B-A3B-GGUF", "downloads": 900, "likes": 0, "sees_photos": True}
    assert [r["repo"] for r in mb.browse("photos", get, lambda: clock[0])] == ["unsloth/Big-35B-A3B-GGUF", "bartowski/Edge-E2B-it-GGUF"]
    assert [r["repo"] for r in mb.browse("small", get, lambda: clock[0])] == ["bartowski/Edge-E2B-it-GGUF", "unsloth/Small-4B-GGUF", "unsloth/Mid-9B-GGUF"]
    assert len(asked) == len(mb.SOURCES)                           # three lists from one answer
    clock[0] += mb.BROWSE_KEEP_S - 1
    mb.browse("everyday", get, lambda: clock[0])
    assert len(asked) == len(mb.SOURCES)
    clock[0] += 2                                                  # an hour on: asked again
    mb.browse("everyday", get, lambda: clock[0])
    assert len(asked) == 2 * len(mb.SOURCES)
    # Popular now: huggingface.co's own order of what rises, each account in turn, one entry a model.
    asked.clear()
    assert [r["repo"] for r in mb.browse("popular", get, lambda: clock[0])] == [
        "unsloth/Big-35B-A3B-GGUF", "unsloth/Small-4B-GGUF", "bartowski/Edge-E2B-it-GGUF", "unsloth/Mid-9B-GGUF"]
    assert all("sort=trendingScore" in u for u in asked) and len(asked) == len(mb.SOURCES)
    with pytest.raises(ValueError):
        mb.browse("everything", get)
    with pytest.raises(ValueError):
        mb.listing("author=x&sort", get)


def test_a_list_nobody_answers_is_unreachable_and_not_kept():
    get, asked = hf({})
    with pytest.raises(mb.Unreachable):
        mb.browse("popular", get, lambda: 0.0)
    get, asked = hf(ROWS)
    assert mb.browse("popular", get, lambda: 0.0)                  # the next try asks again
    assert mb.BROWSE_TIMEOUT_S <= 6                                # a short wait each


def test_sizes_are_read_from_names():
    assert mb.billions("unsloth/Qwen3.5-9B-GGUF") == 9 and mb.billions("unsloth/Qwen3.6-35B-A3B-GGUF") == 35
    assert mb.billions("unsloth/gemma-4-E4B-it-GGUF") == 4 and mb.billions("a/Tiny-0.8B") == 0.8 and mb.billions("a/NoSize-GGUF") is None
    assert mb.billions("a/CyberB-GGUF") is None


def test_the_shelfs_downloads_come_from_the_list_or_are_asked_for_alone():
    get, asked = hf(ROWS)
    got = mb.downloads_of(["unsloth/Small-4B-GGUF", "other/Alone-GGUF", "gone/Away-GGUF", "not a repo"], get, lambda: 5.0)
    assert got == {"unsloth/Small-4B-GGUF": 300, "other/Alone-GGUF": 77}                 # one that cannot be read is left out
    n = len(asked)
    assert mb.downloads_of(["other/Alone-GGUF"], get, lambda: 6.0) == {"other/Alone-GGUF": 77} and len(asked) == n      # kept
    assert mb.downloads_of(["other/Alone-GGUF"], hf({})[0], lambda: 7.0) == {"other/Alone-GGUF": 77}                     # also when the list is down


def test_a_picture_part_with_a_name_every_project_uses_is_kept_under_one_of_its_own(tmp_path):
    assert mb.picture_name("unsloth/Qwen3.5-9B-GGUF", "mmproj-BF16.gguf") == "mmproj-Qwen3.5-9B-BF16.gguf"
    assert mb.picture_name("unsloth/Tiny-4B-GGUF", "mmproj-F16.gguf") == "mmproj-Tiny-4B-F16.gguf"
    assert mb.picture_name("unsloth/Tiny-4B-GGUF", "mmproj-Tiny-4B-BF16.gguf") == "mmproj-Tiny-4B-BF16.gguf"      # says which model already
    path = tmp_path / "model-pc.json"
    pc.new_token(path)
    tree = [{"type": "file", "path": "Tiny-4B-Q4_K_M.gguf", "size": 2_500_000_000}, {"type": "file", "path": "mmproj-BF16.gguf", "size": 900_000_000}]
    mid = pc.add_found(mb.files("unsloth/Tiny-4B-GGUF", lambda url: tree), "Tiny-4B-Q4_K_M.gguf", True, path)
    conf = pc.load(path)
    assert pc._wanted_files(conf["downloads"], pc.catalogue(conf))[1] == {
        "repo": "unsloth/Tiny-4B-GGUF", "file": "mmproj-BF16.gguf", "size": 900_000_000, "as": "mmproj-Tiny-4B-BF16.gguf"}
    pc._finish_downloads(conf, {"downloads": [{"file": "Tiny-4B-Q4_K_M.gguf", "got": 2_500_000_000, "state": "done"}, {"file": "mmproj-BF16.gguf", "got": 900_000_000, "state": "done"}]}, path)
    assert pc.load(path)["downloads"] == [mid]                                            # under the shared name: not finished
    pc._finish_downloads(conf, {"downloads": [{"file": "Tiny-4B-Q4_K_M.gguf", "got": 2_500_000_000, "state": "done"}, {"file": "mmproj-Tiny-4B-BF16.gguf", "got": 900_000_000, "state": "done"}]}, path)
    assert next(m for m in pc.load(path)["models"] if m["id"] == mid)["mmproj"] == "C:\\llama\\models\\mmproj-Tiny-4B-BF16.gguf"


BIG_TREE = [{"type": "file", "path": f"Tiny-4B-{q}.gguf", "size": int(gb * G)} for q, gb in
            (("UD-IQ2_M", 1.5), ("Q3_K_M", 2), ("Q4_K_M", 2.5), ("Q5_K_M", 3), ("Q6_K", 3.5), ("Q8_0", 4.5), ("BF16", 90))] + [
           {"type": "file", "path": "Tiny-4B-Q8_0-00001-of-00002.gguf", "size": 4 * G}, {"type": "file", "path": "mmproj-Tiny-4B-BF16.gguf", "size": G}]
HW16 = {"gpus": [{"name": "Example Graphics 16", "memory": 16 * G}], "memory": 64 * G, "disk_free": 5 * G, "threads": 24}


def test_a_projects_files_are_rated_for_this_pc_with_the_window_it_would_get():
    conf = {"models": [{"id": "a", "model": "C:\\m\\a.gguf", "window": 32768, "kv_cache": "q8_0"}]}
    seen = {"hardware": HW16, "files": [{"path": "C:\\m\\a.gguf", "size": 20 * G}]}
    out = pc.rated_files(mb.files("unsloth/Tiny-4B-GGUF", lambda url: BIG_TREE), conf, seen)
    assert out["window"] == 32768 and out["picture_size"] == G and out["here"] == [20 * G]
    by = {m["quant"] + ("-parts" if m["in_parts"] else ""): m for m in out["models"]}
    assert by["Q4_K_M"]["fit"]["code"] == "gpu" and by["BF16"]["fit"]["code"] == "large"
    assert by["Q4_K_M"]["fit"]["needed"] == int(2.5 * G) + G + 32768 * 65536 * 8.5 / 8 + G                # file, picture, window, a gigabyte
    assert [m["file"] for m in out["models"] if m["recommended"]] == ["Tiny-4B-Q4_K_M.gguf", "Tiny-4B-Q6_K.gguf", "Tiny-4B-Q8_0.gguf"]
    assert by["Q8_0"]["fit"].get("no_room") is True and "no_room" not in by["Q3_K_M"]["fit"]              # 5 GB free: 4.5 + 1 + 2 does not go
    # Before the PC has said what it has: compared with what it runs, and Q4_K_M alone is offered first.
    out = pc.rated_files(mb.files("unsloth/Tiny-4B-GGUF", lambda url: BIG_TREE), conf, {"files": seen["files"]})
    by = {m["quant"] + ("-parts" if m["in_parts"] else ""): m for m in out["models"]}
    assert by["Q4_K_M"]["fit"]["code"] == "like" and by["BF16"]["fit"]["code"] == "larger"
    assert [m["file"] for m in out["models"] if m["recommended"]] == ["Tiny-4B-Q8_0.gguf", "Tiny-4B-Q6_K.gguf", "Tiny-4B-Q4_K_M.gguf"][::-1]
    # No model on the PC yet: the window of Logos's own first model.
    assert pc.rated_files(mb.files("unsloth/Tiny-4B-GGUF", lambda url: BIG_TREE), {}, {})["window"] == 135168


def test_the_find_endpoint_browses_rates_and_is_for_whoever_manages_logos(tmp_path, monkeypatch):
    role = {"v": "admin"}

    class Db:
        def get_user_by_id(self, uid):
            return {"username": uid}
    monkeypatch.setattr(dashboard_api, "auth_db", Db())

    @web.middleware
    async def as_user(request, handler):
        request["current_user"] = {"sub": "gary", "role": role["v"]}
        return await handler(request)
    app = web.Application(middlewares=[as_user])
    path = tmp_path / "model-pc.json"
    pc.register(app, path)
    pc.new_token(path)
    pc.sync({"watcher": "8", "hardware": HW16}, path)
    get, asked = hf(ROWS)
    # No network: every question goes to the stand-in (a project's files through ``files``, whose own fetch is bound).
    monkeypatch.setattr(mb, "fetch", lambda url, timeout=0: get(url))
    real_files = mb.files
    monkeypatch.setattr(mb, "files", lambda repo: real_files(repo, lambda url: BIG_TREE))

    async def flow():
        async with TestClient(TestServer(app)) as c:
            r = await c.get("/api/v2/models/pc/find?browse=small")
            assert r.status == 200 and [x["repo"] for x in (await r.json())["results"]] == ["bartowski/Edge-E2B-it-GGUF", "unsloth/Small-4B-GGUF", "unsloth/Mid-9B-GGUF"]
            r = await c.get("/api/v2/models/pc/find?browse=everything")
            assert r.status == 400 and "error" in await r.json()
            r = await (await c.get("/api/v2/models/pc/find?repo=unsloth/Tiny-4B-GGUF")).json()
            assert r["window"] == 135168 and sum(m["recommended"] for m in r["models"]) == 3 and all("fit" in m for m in r["models"])
            assert next(m for m in r["models"] if m["quant"] == "BF16")["fit"]["words"] == "Too large"
            r = await (await c.get("/api/v2/models/pc/find?shelf=1")).json()
            assert set(r["downloads"]) == {c["repo"] for c in pc.CATALOGUE.values()} and set(r["downloads"].values()) == {77}
            mb._kept.clear()
            monkeypatch.setattr(mb, "fetch", lambda url, timeout=0: (_ for _ in ()).throw(mb.Unreachable("down")))
            r = await c.get("/api/v2/models/pc/find?browse=popular")
            assert r.status == 502 and (await r.json())["error"] == "huggingface.co did not answer just now."
            r = await c.get("/api/v2/models/pc/find?shelf=1")
            assert r.status == 200 and (await r.json()) == {"downloads": {}}                 # the cards keep their dash
            role["v"] = "user"
            for q in ("browse=popular", "shelf=1", "repo=unsloth/Tiny-4B-GGUF", "q=tiny"):
                assert (await c.get(f"/api/v2/models/pc/find?{q}")).status == 403, q
    asyncio.run(flow())
