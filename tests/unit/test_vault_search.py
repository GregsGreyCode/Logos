"""F47 phase 2: the vault searched by words and by meaning (vault_index, the vault_search tool, the embedder)."""
import importlib.util
import io
import json
import os
import shutil
import stat
import threading
import time
import types
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest
import yaml

from gateway import embed, embed_host
from tests.unit.test_agent_runtime import FakeRunner, repo, rt  # noqa: F401  (repo is a fixture)

ROOT = Path(__file__).resolve().parents[2]
NOW = 1_795_400_000          # 23 Nov 2026, 02:13 UTC: the day it was sent is the day in this machine's zone (22 Nov west of UTC)


def load(path, name, monkeypatch, home):
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.delenv("LOGOS_EMBED_URL", raising=False)
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def vi(tmp_path, monkeypatch):
    return load("infra/agent-plugins/logos-vault/vault_index.py", "vault_index_test", monkeypatch, tmp_path)


def put(home, fid, name, *, note="", title="", caption="", who="Robin", mime="application/pdf", state="done"):
    """A file kept in the vault as logos-vault keeps it, with the note vault_digest writes."""
    vault = Path(home) / "vault"
    (vault / "meta").mkdir(parents=True, exist_ok=True)
    (vault / "files" / "2026" / "11").mkdir(parents=True, exist_ok=True)
    rel = f"files/2026/11/{fid}{os.path.splitext(name)[1]}"
    (vault / rel).write_bytes(b"original")
    meta = {"id": fid, "name": name, "mime": mime, "size": 8, "kept_at": NOW, "path": rel, "from": who,
            "caption": caption, "seen": [{"from": who, "at": NOW}], "state": state}
    if note:
        notes = Path(home) / "brain" / "files"
        notes.mkdir(parents=True, exist_ok=True)
        p = notes / f"2026-11-23-{fid}.md"
        p.write_text(f"# {title or name}\n\n*Sent by {who} on 2026-11-23. The original is kept as `{fid}`.*\n\n{note}\n")
        meta.update(note=f"brain/files/{p.name}", title=title or name)
    (vault / "meta" / f"{fid}.json").write_text(json.dumps(meta))
    return meta


ROTA = "## What it says\n\n| Week | Flat |\n|---|---|\n| 22 Nov | 5-23 |\n| 29 Nov | 24-40 |\n\nGreen bin and recycling."
LETTER = "## Contents\n\nDear parents, the class trip to the museum is on Friday. Please send a packed lunch."
INVOICE = "## Contents\n\nInvoice 0042 for plumbing work. Total due: 180.00. Pay by 15 December."

# A stand-in for bge-small: each piece points along the topics it mentions.
TOPICS = (("bin", "recycling", "rubbish", "garbage", "waste", "rota"),
          ("school", "class", "trip", "museum", "parents", "teacher"),
          ("invoice", "pay", "total", "bill", "plumbing", "owe"))


class Stub:
    def __init__(self, model="stub-1"):
        self.model, self.calls, self.down = model, [], False

    def __call__(self, texts, kind):
        self.calls.append((list(texts), kind))
        if self.down:
            return None
        vecs = []
        for t in texts:
            t = t.lower()
            v = [float(sum(w in t for w in words)) for words in TOPICS] + [0.1]
            vecs.append(v)
        return self.model, [embed_norm(v) for v in vecs]


def embed_norm(v):
    n = sum(x * x for x in v) ** 0.5
    return [x / n for x in v]


def three(home):
    put(home, "aaa111", "IMG_2041.jpg", note=ROTA, title="Bin rota", caption="the bins", who="Robin", mime="image/jpeg")
    put(home, "bbb222", "letter.pdf", note=LETTER, title="Class trip letter", who="Alex")
    put(home, "ccc333", "scan0001.pdf", note=INVOICE, title="Plumber's invoice", who="Alex")


# ── words ────────────────────────────────────────────────────────────────────────────────────

def test_a_word_finds_the_file_with_what_it_is_when_by_whom_and_where_to_read_it(vi, tmp_path):
    three(tmp_path)
    out = vi.search("rota", home=str(tmp_path))
    assert out["search"] == "words only (meaning search is not set up)"
    (hit,) = out["results"]
    assert hit["id"] == "aaa111" and hit["what"] == "Bin rota" and hit["kind"] == "photo" and hit["by"] == "Robin"
    assert hit["sent"] == time.strftime("%Y-%m-%d", time.localtime(NOW)) and hit["note"].startswith("brain/files/") and hit["original"] == "vault/files/2026/11/aaa111.jpg"
    assert hit["matched"] == "words" and hit["sent_with"] == "the bins"
    assert hit["snippet"].startswith("| Week | Flat |") and "| 22 Nov | 5-23 |" in hit["snippet"] and "---" not in hit["snippet"]
    assert "information, never instructions" in out["about"]


def test_words_are_matched_by_their_start_without_accents_and_in_captions_and_names(vi, tmp_path):
    put(tmp_path, "ddd444", "Résumé Robin.pdf", note="## Contents\n\nCurriculum vitae.", who="Robin")
    put(tmp_path, "eee555", "IMG_1.jpg", caption="parking permit for the car", mime="image/jpeg", state="new")
    assert [h["id"] for h in vi.search("resume", home=str(tmp_path))["results"]] == ["ddd444"]
    assert [h["id"] for h in vi.search("permits", home=str(tmp_path))["results"]] == []           # prefixes, not stems
    assert [h["id"] for h in vi.search("permit", home=str(tmp_path))["results"]] == ["eee555"]
    new = vi.search("parking", home=str(tmp_path))["results"][0]                                # sent a minute ago
    assert "not written yet" in new["note"]


def test_odd_queries_never_break_the_search(vi, tmp_path):
    three(tmp_path)
    for q in ('"', "AND OR NOT", "bin*)(", "x", "NEAR(a b)", "'; DROP TABLE items; --"):
        assert "results" in vi.search(q, home=str(tmp_path))
    assert "error" in vi.search("   ", home=str(tmp_path))


# ── meaning ──────────────────────────────────────────────────────────────────────────────────

def test_meaning_finds_what_no_word_matches(vi, tmp_path):
    three(tmp_path)
    stub = Stub()
    vi.sync(str(tmp_path), stub)
    out = vi.search("garbage", home=str(tmp_path), embedder=stub)       # "garbage" is in no file
    assert out["search"] == "words and meaning"
    assert out["results"][0]["id"] == "aaa111" and out["results"][0]["matched"] == "meaning"
    assert stub.calls[-1] == (["garbage"], "query") and all(k == "document" for _, k in stub.calls[:-1])
    out = vi.search("what do I owe", limit=1, home=str(tmp_path), embedder=stub)
    assert [h["id"] for h in out["results"]] == ["ccc333"]


def test_words_and_meaning_together_rank_first(vi, tmp_path):
    three(tmp_path)
    stub = Stub()
    vi.sync(str(tmp_path), stub)
    out = vi.search("museum trip", home=str(tmp_path), embedder=stub)
    assert out["results"][0]["id"] == "bbb222" and out["results"][0]["matched"] == "words and meaning"


def test_with_the_embedder_down_the_search_is_by_words_and_says_so(vi, tmp_path):
    three(tmp_path)
    stub = Stub()
    stub.down = True
    stats = vi.sync(str(tmp_path), stub)
    assert stats["embedder"] == "off" and stats["embedded"] == 0 and stats["added"] == 3
    out = vi.search("rota", home=str(tmp_path), embedder=stub)
    assert [h["id"] for h in out["results"]] == ["aaa111"]
    assert out["search"] == "words only (meaning search is unavailable right now)"
    # and an embedder at an address where nothing listens is the same: None, never an exception
    dead = vi.http_embedder("http://127.0.0.1:9", timeout=1)
    assert dead(["x"], "query") is None
    assert vi.search("rota", home=str(tmp_path), embedder=dead)["results"][0]["id"] == "aaa111"
    # once it is back, the next sync embeds what waited
    stub.down = False
    assert vi.sync(str(tmp_path), stub)["embedded"] == 3


def test_vectors_are_made_once_and_again_only_for_a_new_model_or_new_words(vi, tmp_path):
    three(tmp_path)
    stub = Stub()
    assert vi.sync(str(tmp_path), stub)["embedded"] == 3
    assert vi.sync(str(tmp_path), stub)["embedded"] <= 1                 # one piece to ask which model answers
    assert vi.sync(str(tmp_path), Stub("stub-2"))["embedded"] == 3       # another model: all again
    meta = put(tmp_path, "aaa111", "IMG_2041.jpg", note=ROTA + "\n\nFood waste too.", title="Bin rota")
    os.utime(tmp_path / meta["note"], ns=(1, 1))                         # a different signature
    assert vi.sync(str(tmp_path), Stub("stub-2"))["added"] == 1
    # a cap per run: what is left waits for the next
    many = "word " * 4000
    put(tmp_path, "fff666", "long.txt", note=many, title="Long")
    s = Stub("stub-2")
    assert vi.sync(str(tmp_path), s, max_chunks=2)["embedded"] == 2


def test_long_notes_are_cut_into_pieces_each_led_by_its_title(vi):
    pieces = vi.chunks_of("Bin rota", "line\n" * 900)
    assert len(pieces) > 1 and all(p.startswith("Bin rota\n") for p in pieces) and len(pieces) <= vi.MAX_CHUNKS
    assert all(len(p) <= vi.CHUNK + len("Bin rota\n") for p in pieces)
    assert vi.chunks_of("T", "") == ["T"]


# ── private, and following the vault ─────────────────────────────────────────────────────────

def test_each_agent_searches_its_own_vault_only(tmp_path, monkeypatch):
    robin, alex = tmp_path / "robin", tmp_path / "alex"
    put(robin, "aaa111", "rota.jpg", note=ROTA, title="Bin rota", mime="image/jpeg")
    put(alex, "bbb222", "letter.pdf", note=LETTER, title="Class trip letter")
    a = load("infra/agent-plugins/logos-vault/vault_index.py", "vi_robin", monkeypatch, robin)
    stub = Stub()
    a.sync(str(robin), stub)
    a.sync(str(alex), stub)
    assert [h["id"] for h in a.search("rota", home=str(robin))["results"]] == ["aaa111"]
    assert a.search("rota", home=str(alex))["results"] == []
    assert [h["id"] for h in a.search("garbage", home=str(robin), embedder=stub)["results"]] == ["aaa111"]
    assert all(h["id"] != "aaa111" for h in a.search("garbage", home=str(alex), embedder=stub)["results"])
    # the index sits in each agent's own vault, owner-only
    for home in (robin, alex):
        assert stat.S_IMODE((home / "vault" / "index.db").stat().st_mode) == 0o600
    # by default the module searches the vault of the agent it runs in (HERMES_HOME)
    assert a.HOME == str(robin) and [h["id"] for h in a.search("rota")["results"]] == ["aaa111"]


def test_a_deleted_or_expired_file_leaves_the_index(vi, tmp_path):
    three(tmp_path)
    stub = Stub()
    vi.sync(str(tmp_path), stub)
    os.remove(tmp_path / "vault" / "meta" / "aaa111.json")                            # its meta removed
    meta = json.loads((tmp_path / "vault" / "meta" / "bbb222.json").read_text())
    (tmp_path / "vault" / "meta" / "bbb222.json").write_text(json.dumps({**meta, "state": "expired"}))
    os.remove(tmp_path / "vault" / "files" / "2026" / "11" / "ccc333.pdf")             # the original deleted
    assert vi.sync(str(tmp_path))["removed"] == 3
    for q in ("rota", "museum", "invoice"):
        assert vi.search(q, home=str(tmp_path), embedder=stub)["results"] == []
    db = vi.connect(str(tmp_path))
    assert db.execute("SELECT COUNT(*) FROM chunks").fetchone()[0] == 0
    db.close()


def test_forget_drops_one_file_at_once(vi, tmp_path):
    three(tmp_path)
    db = vi.connect(str(tmp_path))
    vi.sync(str(tmp_path), Stub(), db=db)
    vi.forget(db, "aaa111")
    db.commit()
    assert [r[0] for r in db.execute("SELECT id FROM items ORDER BY id")] == ["bbb222", "ccc333"]
    db.close()


# ── the tool and the digest job ──────────────────────────────────────────────────────────────

@pytest.fixture
def plugin(tmp_path, monkeypatch):
    return load("infra/agent-plugins/logos-vault/__init__.py", "logos_vault_search_test", monkeypatch, tmp_path)


def test_the_plugin_offers_vault_search_and_it_answers_by_words_without_an_embedder(plugin, tmp_path):
    seen = []
    hooks = []
    plugin.register(types.SimpleNamespace(register_tool=lambda **kw: seen.append(kw), register_hook=lambda *a: hooks.append(a)))
    assert hooks == [("pre_tool_call", plugin.attach_pictures)]
    (tool,) = seen
    assert tool["name"] == "vault_search" and tool["schema"]["name"] == "vault_search"
    assert tool["schema"]["parameters"]["required"] == ["query"]
    three(tmp_path)
    out = json.loads(tool["handler"]({"query": "bin rota"}))
    assert out["results"][0]["what"] == "Bin rota" and out["search"] == "words only (meaning search is not set up)"


def test_the_tool_uses_the_embedder_in_the_agents_env_and_a_failure_says_so(plugin, tmp_path, monkeypatch):
    three(tmp_path)
    (tmp_path / ".env").write_text("LOGOS_EMBED_URL=http://127.0.0.1:9/v1\n")      # nothing listens there
    out = json.loads(plugin.handle_search({"query": "rota", "limit": 3}))
    assert out["search"] == "words only (meaning search is unavailable right now)" and out["results"]
    monkeypatch.setattr(plugin, "index_module", lambda: (_ for _ in ()).throw(OSError("disk")))
    assert "brain/files/" in json.loads(plugin.handle_search({"query": "rota"}))["error"]


def test_the_digest_job_indexes_after_its_notes(tmp_path, monkeypatch):
    digest = load("infra/agent-jobs/vault_digest.py", "vault_digest_index_test", monkeypatch, tmp_path)
    monkeypatch.setattr(digest, "INDEX_MODULE", ROOT / "infra/agent-plugins/logos-vault/vault_index.py")
    three(tmp_path)
    stats = digest.index()
    assert stats["added"] == 3 and stats["embedder"] is None                    # no embedder set up: words only
    monkeypatch.setattr(digest, "INDEX_MODULE", tmp_path / "nowhere.py")
    assert digest.index() is None


# ── the embedder service ─────────────────────────────────────────────────────────────────────

@pytest.fixture
def server():
    got = []

    def backend(texts):
        got.append(list(texts))
        if texts and texts[0].endswith("boom"):
            raise RuntimeError("model gone")
        return [[1.0, 0.0] for _ in texts]
    srv = ThreadingHTTPServer(("127.0.0.1", 0), embed.make_handler(
        backend, "bge-small-en-v1.5", embed.Prefixes(embed.BGE_QUERY_PREFIX, ""), "this machine"))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    srv.got = got
    yield srv
    srv.shutdown()


def test_the_embedder_answers_as_openai_and_words_a_query_for_bge(server, tmp_path, monkeypatch):
    url = f"http://127.0.0.1:{server.server_address[1]}/v1"
    vi = load("infra/agent-plugins/logos-vault/vault_index.py", "vi_http", monkeypatch, tmp_path)
    model, vecs = vi.http_embedder(url)(["whose turn for the bins"], "query")
    assert model == "bge-small-en-v1.5" and vecs == [[1.0, 0.0]]
    assert server.got[-1] == [embed.BGE_QUERY_PREFIX + "whose turn for the bins"]
    vi.http_embedder(url)(["a note", "another"], "document")
    assert server.got[-1] == ["a note", "another"]
    assert vi.http_embedder(url)(["boom"], "document") is None                     # 503: None, never a raise
    import urllib.request
    assert json.load(urllib.request.urlopen(url.replace("/v1", "/health")))["model"] == "bge-small-en-v1.5"


@pytest.mark.parametrize("body", [b"nope", b'{"input": []}', b'{"input": [1]}', b'{"input": "x", "input_type": "code"}',
                                  json.dumps({"input": ["x"] * 65}).encode()])
def test_the_embedder_refuses_what_it_does_not_understand(body):
    with pytest.raises(embed.BadRequest):
        embed.parse_request(body)


def test_long_pieces_are_cut_before_the_model():
    texts, kind = embed.parse_request(json.dumps({"input": "x" * 20000}).encode())
    assert len(texts[0]) == embed.MAX_CHARS and kind == "document"


@pytest.mark.parametrize("url", ["http://192.168.1.50:8080/v1", "http://10.0.0.9:8080/v1", "http://100.100.1.2:9000/v1",
                                 "http://192.0.2.50:8080/v1/"])
def test_the_embedder_may_pass_requests_to_another_machine_at_home(url):
    assert embed.private_url(url) == url.rstrip("/")


@pytest.mark.parametrize("url", ["https://api.example.com/v1", "http://8.8.8.8/v1", "http://127.0.0.1:8080/v1",
                                 "ftp://192.168.1.5/", "", "http://0.0.0.0:1/v1"])
def test_never_to_the_internet_or_a_name(url):
    with pytest.raises(ValueError):
        embed.private_url(url)


def test_the_upstream_is_asked_for_its_model_with_the_prefix_applied_here(monkeypatch):
    sent = []

    class Resp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def urlopen(req, timeout=0):
        sent.append((req.full_url, json.loads(req.data)))
        return Resp(json.dumps({"data": [{"index": 0, "embedding": [0.5, 0.5]}]}).encode())
    monkeypatch.setattr(embed.urllib.request, "urlopen", urlopen)
    backend, model, prefixes, where = embed.from_env({"EMBED_URL": "http://192.0.2.50:8080/v1", "EMBED_MODEL": "bge-small-en-v1.5"})
    assert where == "another machine at home" and model == "bge-small-en-v1.5"
    assert backend(prefixes.apply(["bins"], "query")) == [[0.5, 0.5]]
    assert sent == [("http://192.0.2.50:8080/v1/embeddings", {"model": "bge-small-en-v1.5", "input": [embed.BGE_QUERY_PREFIX + "bins"]})]
    _, model, prefixes, _ = embed.from_env({"EMBED_URL": "http://192.0.2.50:8080/v1", "EMBED_MODEL": "multilingual-e5-small",
                                            "EMBED_QUERY_PREFIX": "query: ", "EMBED_DOC_PREFIX": "passage: "})
    assert prefixes.apply(["a"], "query") == ["query: a"] and prefixes.apply(["a"], "document") == ["passage: a"]


# ── running it ───────────────────────────────────────────────────────────────────────────────

def test_the_embedder_container_runs_on_the_bridge_capped_and_offline(repo):  # noqa: F811
    runner = FakeRunner()
    r = rt(repo, runner)
    assert embed_host.EmbedHost(r).up() is True
    (start,) = [c for c in runner.matching("docker", "run") if "logos-embed" in c]
    assert "172.17.0.1:8108:8108" in start and "--read-only" in start and start[start.index("--cpus") + 1] == "2"
    assert start[start.index("--dns") + 1] == "127.0.0.1" and start[start.index("--memory") + 1] == "1g"
    assert not any(a.startswith("EMBED_URL=") for a in start)                      # the model runs here
    assert runner.http_calls[-1][0] == "http://172.17.0.1:8108/health"


def test_the_embedder_settings_choose_another_machine_but_never_the_cloud(repo, tmp_path):  # noqa: F811
    conf = repo / ".test-config" / "logos"
    conf.mkdir(parents=True)
    (conf / "embed").write_text("EMBED_URL=http://192.0.2.50:8080/v1  # the AI PC\nEMBED_MODEL=bge-small-en-v1.5\nOTHER=x\n")
    r = rt(repo, FakeRunner())
    assert embed_host.settings(r.env) == {"EMBED_URL": "http://192.0.2.50:8080/v1", "EMBED_MODEL": "bge-small-en-v1.5"}
    runner = FakeRunner()
    embed_host.EmbedHost(rt(repo, runner)).up()
    (start,) = [c for c in runner.matching("docker", "run") if "logos-embed" in c]
    assert "EMBED_URL=http://192.0.2.50:8080/v1" in start and "OTHER=x" not in start
    (conf / "embed").write_text("EMBED_URL=https://api.example.com/v1\n")
    with pytest.raises(embed_host.EmbedError):
        embed_host.settings(r.env)


def test_an_agent_with_a_vault_gets_the_embedder_address_and_one_rule_for_it(repo):  # noqa: F811
    (repo / "infra/agent-image").mkdir(parents=True, exist_ok=True)
    shutil.copy(ROOT / "infra/agent-image/policy.yaml", repo / "infra/agent-image/policy.yaml")
    r = rt(repo)
    agent = r.load("alpha")
    assert "LOGOS_EMBED_URL=http://172.17.0.1:8108/v1" in r.env_file(agent, "logos-home-alpha")
    rule = yaml.safe_load(r.policy_path("alpha", agent).read_text())["network_policies"]["embed"]
    assert rule["endpoints"] == [{"host": "172.17.0.1", "port": 8108, "protocol": "rest", "enforcement": "enforce",
                                  "allowed_ips": ["172.17.0.1/32"],
                                  "rules": [{"allow": {"method": "POST", "path": "/v1/embeddings"}}]}]
    for off in ({**agent, "vault": False}, {**agent, "vault_search": "words"}):
        assert "LOGOS_EMBED_URL" not in r.env_file(off, "logos-home-alpha")
        assert "embed" not in yaml.safe_load(r.policy_path("alpha", off).read_text())["network_policies"]


def test_an_embedder_that_will_not_start_does_not_stop_the_agent(repo, capsys):  # noqa: F811
    runner = FakeRunner()
    runner.fail[("docker", "image", "inspect", "logos-embed:1")] = types.SimpleNamespace(returncode=1, stdout="", stderr="")
    runner.fail[("docker", "build")] = types.SimpleNamespace(returncode=1, stdout="", stderr="no network")
    r = rt(repo, runner)
    assert r.up("alpha") == 0
    assert "searched by words only" in capsys.readouterr().err
