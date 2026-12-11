"""Finding a model on huggingface.co and asking the PC for it (gateway/model_browse.py, model_pc.add_found; 11 Dec)."""
import pytest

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
    report = {"downloads": [{"file": "Tiny-4B-Q4_K_M.gguf", "state": "done"}, {"file": "mmproj-Tiny-4B-BF16.gguf", "state": "done"}]}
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
