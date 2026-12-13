"""Brain phase 1 (4 Dec): one long-lived reader per brain, the batched listing with full folder paths and an
ETag, this week's changes apart from it, backlinks, Pinned and Recent per login, and the same refusals as
the rest of the brain (only the agent's owners; no exception for the person who manages Logos).

The brain's shell scripts really run here, on a folder of made-up pages, as they would in the reader
(``docker exec`` is played by ``sh`` with /v pointed at that folder)."""
import asyncio
import json
import os
import subprocess

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import brain_api, brain_reader as b, dashboard_api
from gateway.agent_runtime import Completed

USERS = {"u-gary": {"username": "gary", "display_name": "Gary"}, "u-bela": {"username": "bela", "display_name": "Béla"},
         "u-admin": {"username": "admin", "display_name": "Admin", "role": "admin"}}
DEFS = {
    "gary": {"display_name": "Gary's agent", "owners": ["gary"], "model": {"default": "m"}},
    "household": {"display_name": "Household agent", "owners": ["gary", "bela"], "model": {"default": "m"}},
}
PAGES = {
    "README.md": "# How this brain works\n\nSee [[Quotes]] and [Timeline](projects/House/Kitchen refit/Timeline.md).\n",
    "projects/House/Kitchen refit/Quotes.md": "# Quotes\n\nSee [Timeline](Timeline.md) and [[Worktops]].\n\n## Summary\n- one\n",
    "projects/House/Kitchen refit/Timeline.md": "# Timeline\n\nBack to [[Quotes|the quotes]].\n",
    "projects/House/Kitchen refit/Worktops.md": "Oak, not quartz. [[Missing page]]\n",
    "projects/Garden shed.md": "# Garden shed\n\nNothing about quotes here.\n",
    "daily/2026-12-01.md": "# 2026-12-01\n\n- added Builder C to [[Quotes]]\n- [x](https://example.com/Quotes.md)\n",
    "people/Sam Rivers.md": "# Sam Rivers\n",
    "projects/Trip.sync-conflict-20261119-101500-7RIKTYS.md": "# Trip\n",
    ".trash/old.md": "# Old [[Quotes]]\n",
    "projects/.hidden/x.md": "# Hidden\n",
}


def make_brain(root):
    for rel, text in PAGES.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    (root / "projects/House/Empty folder").mkdir(parents=True)


class FakeDocker:
    """Answers the docker commands the brain sends: volumes, the reader's life, ``exec`` (run here with sh on
    a folder standing for /v) and the short-lived write container."""

    def __init__(self, roots):
        self.roots, self.calls, self.up, self.can_start = roots, [], set(), True

    def run(self, argv, *, input=None, text=True):
        argv = list(argv)
        self.calls.append(argv)
        if argv[:3] == ["docker", "volume", "inspect"]:
            return Completed(0 if argv[3].removeprefix("logos-brain-") in self.roots else 1, "", "")
        if argv[:2] == ["docker", "ps"]:
            name = argv[argv.index("--filter") + 1].split("^")[1].rstrip("$")
            return Completed(0, "abc\n" if name in self.up else "", "")
        if argv[:3] == ["docker", "rm", "-f"]:
            self.up.discard(argv[3])
            return Completed(0, "", "")
        if argv[:3] == ["docker", "run", "-d"]:
            if not self.can_start:
                return Completed(125, "", "no")
            name = argv[argv.index("--name") + 1]
            assert "--network" in argv and argv[argv.index("--network") + 1] == "none"
            assert any(a.endswith(":/v:ro") for a in argv)              # the reader can never write
            self.up.add(name)
            return Completed(0, "id\n", "")
        if argv[:2] == ["docker", "exec"]:
            name = next(a for a in argv[2:] if a.startswith(b.READER_PREFIX))
            if name not in self.up:
                return Completed(1, "", f"Error response from daemon: No such container: {name}")
            env = dict(argv[i + 1].split("=", 1) for i, a in enumerate(argv) if a == "-e")
            return self.sh(name.removeprefix(b.READER_PREFIX), argv[-1], env, input, text)
        if argv[:3] == ["docker", "run", "--rm"]:
            vol = argv[argv.index("-v") + 1].split(":")[0].removeprefix("logos-brain-")
            env = dict(argv[i + 1].split("=", 1) for i, a in enumerate(argv) if a == "-e")
            return self.sh(vol, argv[-1], env, input, text)
        return Completed(0, "", "")

    def sh(self, agent, script, env, input, text=True):
        root = str(self.roots[agent])
        script = script.replace("/v", root).replace("chown 10000:10000", "true")
        if not text and isinstance(input, str):
            input = input.encode()
        p = subprocess.run(["sh", "-c", script], input=input, text=text, capture_output=True,
                           env={**os.environ, **env}, cwd=root)
        return Completed(p.returncode, p.stdout, p.stderr)


class Runtime:
    def __init__(self, runner):
        self.runner, self.sbx_calls = runner, []

    def defined(self):
        return sorted(DEFS)

    def load(self, name):
        return DEFS[name]

    def sbx(self, name, script, input=None):
        self.sbx_calls.append((name, script))
        return ""


class Backend:
    def __init__(self, runtime):
        self.runtime = runtime

    def list(self):
        return []


class Db:
    def __init__(self):
        self.settings, self.audit = {}, []

    def get_user_by_id(self, uid):
        return USERS.get(uid)

    def get_user_settings(self, uid):
        return self.settings.get(uid)

    def update_user_settings(self, uid, **kw):
        self.settings.setdefault(uid, {}).update(kw)

    def write_audit_log(self, *a, **k):
        self.audit.append((a, k))

    def get_agent_by_name(self, name):
        return {"id": f"agent_{name}", "name": name}


@pytest.fixture()
def brains(tmp_path):
    roots = {}
    for agent in ("gary", "household"):
        roots[agent] = tmp_path / agent
        roots[agent].mkdir()
        make_brain(roots[agent])
    b.forget("gary"), b.forget("household")
    yield FakeDocker(roots)
    b.forget("gary"), b.forget("household")


@pytest.fixture()
def api(brains, monkeypatch):
    db = Db()
    runtime = Runtime(brains)
    monkeypatch.setattr(dashboard_api, "auth_db", db)
    monkeypatch.setattr(dashboard_api.agent_chat, "sync_definitions",
                        lambda rt, _db: {n: dashboard_api.agent_chat.owners_of(d) for n, d in DEFS.items()})
    monkeypatch.setattr(brain_api, "INDEX_REFRESH_DELAY", 0)

    def go(user_id, method, path, body=None, headers=None):
        @web.middleware
        async def as_user(request, handler):
            request["current_user"] = {"sub": user_id, "role": USERS[user_id].get("role", "user")}
            return await handler(request)

        async def flow():
            app = web.Application(middlewares=[as_user])
            app["sandbox_backend"] = Backend(runtime)
            dashboard_api.register(app)
            async with TestClient(TestServer(app)) as client:
                client.session.cookie_jar.update_cookies({"csrf_token": "t"})
                r = await client.request(method, path, json=body, headers={"X-CSRF-Token": "t", **(headers or {})})
                out = await r.json() if r.content_type == "application/json" else None
                await asyncio.sleep(0.05)                    # the index rebuild, scheduled after a save
                tasks = list((app.get("brain_index_tasks") or {}).values())
                if tasks:
                    await asyncio.gather(*tasks, return_exceptions=True)
                return r.status, out, r.headers
        return asyncio.run(flow())
    go.db, go.runtime, go.docker = db, runtime, brains
    return go


# ── the listing ──────────────────────────────────────────────────────────────

def test_listing_gives_each_page_its_full_folder_and_skips_hidden_ones(brains):
    d = b.list_index(Runtime(brains), "gary")
    by = {p["path"]: p for p in d["pages"]}
    assert by["projects/House/Kitchen refit/Quotes.md"]["folder"] == "projects/House/Kitchen refit"
    assert by["projects/House/Kitchen refit/Quotes.md"]["title"] == "Quotes"
    assert by["projects/House/Kitchen refit/Worktops.md"]["title"] == "Worktops"       # no "# " line: the file name
    assert by["README.md"]["folder"] == "" and by["README.md"]["size"] > 0
    assert not any(p.startswith((".trash", "projects/.hidden")) for p in by)
    assert {"projects", "projects/House", "projects/House/Kitchen refit", "projects/House/Empty folder", "daily", "people"} <= set(d["folders"])
    assert not any(f.startswith(".") or "/." in f for f in d["folders"])
    assert d["conflicts"] == [{"path": "projects/Trip.sync-conflict-20261119-101500-7RIKTYS.md", "of": "projects/Trip.md",
                               "modified": d["conflicts"][0]["modified"], "title": "Trip"}]
    assert len(d["version"]) == 20


def test_parse_index_handles_odd_names_and_its_version_follows_the_pages():
    out = ("F\t./a\nM\t./a/x:# y.md\t100\t5\nM\t./b.md\t90\t3\n./a/x:# y.md:# Real title\n./b.md:# B\n"
           "M\t./.git/c.md\t1\t1\n")
    d = b.parse_index(out)
    assert [(p["path"], p["title"]) for p in d["pages"]] == [("a/x:# y.md", "Real title"), ("b.md", "B")]
    assert d["version"] != b.parse_index(out.replace("\t100\t", "\t101\t"))["version"]
    assert d["version"] == b.parse_index(out)["version"]


def test_changes_are_parsed_apart_from_the_listing():
    titles = {"projects/Trip.md": "Trip to Lisbon", "daily/2026-11-16.md": "2026-11-16"}
    out = ("C\t190\ndaily/2026-11-16.md\nprojects/Trip.md\nC\t150\nprojects/Trip.md\ngone.md\n"
           "D\tprojects/Trip.md\t3\t1\nA\tprojects/Trip.md\t- Booked the **ferry**\n")
    assert b.parse_changes(out, titles) == [
        {"path": "daily/2026-11-16.md", "when": 190, "title": "2026-11-16", "summary": "", "added": 0, "removed": 0},
        {"path": "projects/Trip.md", "when": 190, "title": "Trip to Lisbon", "summary": "Booked the ferry", "added": 3, "removed": 1}]


def test_one_reader_is_started_and_then_reused(brains):
    rt = Runtime(brains)
    b.list_index(rt, "gary")
    b.read_page(rt, "gary", "README.md")
    b.search(rt, "gary", "quotes")
    starts = [c for c in brains.calls if c[:3] == ["docker", "run", "-d"]]
    execs = [c for c in brains.calls if c[:2] == ["docker", "exec"]]
    assert len(starts) == 1 and "logos-brainfs-gary" in starts[0]
    assert len(execs) >= 4                                     # the first failed (no reader yet), then each call
    assert not [c for c in brains.calls if c[:3] == ["docker", "run", "--rm"]]     # no container per call
    # the reader went away (idle): started again on the next call
    brains.up.clear(); b.forget("gary")
    b.list_index(rt, "gary")
    assert len([c for c in brains.calls if c[:3] == ["docker", "run", "-d"]]) == 2


def test_the_listing_is_kept_a_moment_and_dropped_on_a_write(brains):
    rt = Runtime(brains)
    v1 = b.list_index(rt, "gary")["version"]
    n = len(brains.calls)
    assert b.list_index(rt, "gary")["version"] == v1 and len(brains.calls) == n        # cached
    page = b.read_page(rt, "gary", "projects/Garden shed.md")
    b.write_page(rt, "gary", "projects/Garden shed.md", "# Garden shed\n\nNew roof.\n", page["modified"])
    assert b.list_index(rt, "gary")["version"] != v1


def test_without_a_reader_it_still_reads_the_old_way(brains):
    brains.can_start = False
    page = b.read_page(Runtime(brains), "gary", "README.md")
    assert page["title"] == "How this brain works" and len(page["version"]) == 64
    assert [c for c in brains.calls if c[:3] == ["docker", "run", "--rm"]]


def test_a_brain_with_no_volume_is_refused_and_none_is_made(brains):
    with pytest.raises(b.BrainError, match="no brain"):
        b.list_index(Runtime(brains), "nobody")
    assert not [c for c in brains.calls if c[:2] == ["docker", "run"]]


def test_reading_paths_stay_inside_the_brain(brains):
    rt = Runtime(brains)
    for bad in ("../x.md", "/etc/passwd.md", ".trash/old.md", "projects/.hidden/x.md", "a//b.md"):
        with pytest.raises(b.BrainError):
            b.read_page(rt, "gary", bad)
    with pytest.raises(b.PageMissing):
        b.read_page(rt, "gary", "projects/Nothing.md")
    for bad in ("..", "a/../b", ".git", "a/.x/b"):
        with pytest.raises(b.BrainError):
            b.safe_folder(bad)
    assert b.safe_folder("projects/House") == "projects/House/" and b.safe_folder("") == ""


# ── links ────────────────────────────────────────────────────────────────────

def test_links_resolve_like_the_page_view():
    pages = [{"path": p, "title": t} for p, t in (
        ("README.md", "How this brain works"), ("projects/House/Kitchen refit/Quotes.md", "Quotes"),
        ("projects/House/Kitchen refit/Timeline.md", "Timeline"), ("topics/Timeline.md", "Timeline"),
        ("people/Sam Rivers.md", "Sam R."))]
    r = b.Resolver(pages)
    src = "projects/House/Kitchen refit/Quotes.md"
    assert r.resolve("md", "Timeline.md", src) == "projects/House/Kitchen refit/Timeline.md"      # relative path
    assert r.resolve("wiki", "Timeline", src) == "projects/House/Kitchen refit/Timeline.md"       # same folder first
    assert r.resolve("wiki", "Timeline", "README.md") == "topics/Timeline.md"                     # else the shortest path
    assert r.resolve("wiki", "topics/Timeline", src) == "topics/Timeline.md"
    assert r.resolve("wiki", "Sam R.", src) == "people/Sam Rivers.md"                             # by title
    assert r.resolve("md", "../../../README.md", src) == "README.md"
    assert r.resolve("wiki", "Nowhere", src) is None
    assert b.links_in("See [[Quotes|the quotes]], [[a/B#Part]], [T](Time%20line.md#x), [w](https://x.org/a.md), [m](mailto:a)") == [
        ("wiki", "Quotes"), ("wiki", "a/B"), ("md", "Time line.md")]


def test_backlinks_find_every_way_of_linking_a_page(brains):
    out = b.backlinks(Runtime(brains), "gary", "projects/House/Kitchen refit/Quotes.md")
    assert [l["path"] for l in out["links"]] == ["daily/2026-12-01.md", "README.md", "projects/House/Kitchen refit/Timeline.md"]
    assert "Builder C" in out["links"][0]["context"]
    # the garden page only says the word; a hidden page's link and an external link do not count
    assert "projects/Garden shed.md" not in [l["path"] for l in out["links"]]


# ── the endpoints ────────────────────────────────────────────────────────────

def test_listing_has_an_etag_and_answers_304_when_nothing_changed(api):
    status, body, headers = api("u-gary", "GET", "/api/v2/agents/gary/brain")
    assert status == 200 and "changes" not in body
    tag = headers["ETag"]
    assert tag == f'"{body["version"]}"' and "no-cache" in headers["Cache-Control"]
    status, body, _ = api("u-gary", "GET", "/api/v2/agents/gary/brain", headers={"If-None-Match": tag})
    assert status == 304 and body is None
    assert api("u-gary", "GET", "/api/v2/agents/gary/brain", headers={"If-None-Match": '"old"'})[0] == 200


def test_changes_page_backlinks_and_search_answer(api):
    status, body, _ = api("u-gary", "GET", "/api/v2/agents/gary/brain/changes")
    assert status == 200 and body["changes"] == [] and len(body["conflicts"]) == 1         # not a git repo here
    status, page, _ = api("u-gary", "GET", "/api/v2/agents/gary/brain/page?path=projects/House/Kitchen%20refit/Quotes.md")
    assert status == 200 and page["folder"] == "projects/House/Kitchen refit" and page["title"] == "Quotes"
    assert api("u-gary", "GET", "/api/v2/agents/gary/brain/page?path=nope/x.md")[0] == 404
    status, links, _ = api("u-gary", "GET", "/api/v2/agents/gary/brain/backlinks?path=projects/House/Kitchen%20refit/Quotes.md")
    assert status == 200 and len(links["links"]) == 3
    status, hits, _ = api("u-gary", "GET", "/api/v2/agents/gary/brain/search?q=oak")
    assert status == 200 and [h["path"] for h in hits["hits"]] == ["projects/House/Kitchen refit/Worktops.md"]
    assert hits["hits"][0]["title"] == "Worktops" and hits["hits"][0]["folder"] == "projects/House/Kitchen refit"


def test_pins_and_recent_are_kept_per_login(api):
    assert api("u-gary", "GET", "/api/v2/agents/household/brain/shelf")[1] == {"pins": [], "recent": [], "tabs": None}
    assert api("u-gary", "PUT", "/api/v2/agents/household/brain/pins", {"path": "README.md", "pinned": True})[1] == {"pins": ["README.md"]}
    api("u-gary", "PUT", "/api/v2/agents/household/brain/pins", {"path": "projects/House/", "pinned": True})
    api("u-gary", "GET", "/api/v2/agents/household/brain/page?path=people/Sam%20Rivers.md")
    api("u-gary", "GET", "/api/v2/agents/household/brain/page?path=README.md")
    api("u-gary", "GET", "/api/v2/agents/household/brain/page?path=people/Sam%20Rivers.md")
    assert api("u-gary", "GET", "/api/v2/agents/household/brain/shelf")[1] == {
        "pins": ["README.md", "projects/House/"], "recent": ["people/Sam Rivers.md", "README.md"], "tabs": None}
    # the other member of the household has her own; his brain's are apart from the household's
    assert api("u-bela", "GET", "/api/v2/agents/household/brain/shelf")[1] == {"pins": [], "recent": [], "tabs": None}
    assert api("u-gary", "GET", "/api/v2/agents/gary/brain/shelf")[1] == {"pins": [], "recent": [], "tabs": None}
    api("u-gary", "PUT", "/api/v2/agents/household/brain/pins", {"path": "README.md", "pinned": False})
    assert api("u-gary", "GET", "/api/v2/agents/household/brain/shelf")[1]["pins"] == ["projects/House/"]
    # changing an option in Settings keeps them (they are valid prefs)
    assert api("u-gary", "PUT", "/api/v2/me/prefs", {"motion": "calm"})[0] == 200
    assert api("u-gary", "GET", "/api/v2/agents/household/brain/shelf")[1]["pins"] == ["projects/House/"]
    for bad in ("../x.md", ".git/", "x.txt", "", "/"):
        assert api("u-gary", "PUT", "/api/v2/agents/household/brain/pins", {"path": bad, "pinned": True})[0] == 400


@pytest.mark.parametrize("method,path", [
    ("GET", "/api/v2/agents/gary/brain"), ("GET", "/api/v2/agents/gary/brain/changes"),
    ("GET", "/api/v2/agents/gary/brain/page?path=README.md"), ("GET", "/api/v2/agents/gary/brain/search?q=quotes"),
    ("GET", "/api/v2/agents/gary/brain/backlinks?path=README.md"), ("GET", "/api/v2/agents/gary/brain/shelf"),
    ("PUT", "/api/v2/agents/gary/brain/pins"), ("PUT", "/api/v2/agents/gary/brain/page"),
    ("POST", "/api/v2/agents/gary/brain/page")])
def test_someone_elses_brain_is_a_404_even_for_the_admin(api, method, path):
    body = {"path": "README.md", "pinned": True, "text": "x", "modified": 1, "folder": "projects", "title": "X"}
    for who in ("u-bela", "u-admin"):
        assert api(who, method, path, body)[0] == 404
    assert not [c for c in api.docker.calls if c[:2] in (["docker", "exec"], ["docker", "run"])]   # nothing was read
    assert api.db.settings.get("u-bela") is None


def test_a_save_through_logos_rebuilds_the_agents_index_soon(api):
    page = api("u-gary", "GET", "/api/v2/agents/gary/brain/page?path=projects/Garden%20shed.md")[1]
    status, out, _ = api("u-gary", "PUT", "/api/v2/agents/gary/brain/page",
                         {"path": page["path"], "text": "# Garden shed\n\nNew roof.\n", "modified": page["modified"]})
    assert status == 200 and out["version"] == b.version_of("# Garden shed\n\nNew roof.\n")
    assert [n for n, _ in api.runtime.sbx_calls] == ["gary"]
    assert "brain_index.py" in api.runtime.sbx_calls[0][1]
    status, made, _ = api("u-gary", "POST", "/api/v2/agents/gary/brain/page", {"folder": "topics", "title": "Wine"})
    assert status == 200 and made["path"] == "topics/Wine.md"
    assert len(api.runtime.sbx_calls) == 2
    # the new page is in the very next listing (the gateway's copy was dropped)
    assert "topics/Wine.md" in [p["path"] for p in api("u-gary", "GET", "/api/v2/agents/gary/brain")[1]["pages"]]


def test_pins_pref_is_checked():
    ok = dashboard_api._pref_ok
    assert ok("brain_pins", {"gary": ["README.md", "projects/House/"]})
    assert not ok("brain_pins", {"gary": ["../x.md"]})
    assert not ok("brain_pins", {"Gary!": ["README.md"]})
    assert not ok("brain_recent", {"gary": ["README.md", "README.md"]})
    assert not ok("brain_pins", ["README.md"])


def test_this_weeks_changes_come_from_the_brains_history(brains):
    root = brains.roots["gary"]
    g = lambda *a: subprocess.run(["git", "-c", "user.email=a@b.c", "-c", "user.name=agent", *a], cwd=root,   # noqa: E731
                                  capture_output=True, check=True)
    g("init", "-q", "."); g("add", "-A"); g("commit", "-qm", "seed")
    (root / "people/Sam Rivers.md").write_text("# Sam Rivers\n\n- Birthday is **3 June**\n")
    g("add", "-A"); g("commit", "-qm", "sam")
    out = b.list_changes(Runtime(brains), "gary")
    first = out["changes"][0]
    assert first["path"] == "people/Sam Rivers.md" and first["title"] == "Sam Rivers"
    assert first["summary"] == "Birthday is 3 June" and first["added"] == 3
    assert len(out["changes"]) <= 12 and out["conflicts"][0]["of"] == "projects/Trip.md"


# ── editing (Brain phase 2, 5 Dec) ──────────────────────────────────────────────

QUOTES = "projects/House/Kitchen refit/Quotes.md"


def _git(root, *a):
    return subprocess.run(["git", "-c", "user.email=agent@logos.local", "-c", "user.name=agent", "-c", "commit.gpgsign=false", *a],
                          cwd=root, capture_output=True, text=True, check=True).stdout


def _with_history(brains, agent="gary"):
    root = brains.roots[agent]
    _git(root, "init", "-q", ".")
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "seed")
    return root


def _open(api, path=QUOTES, who="u-gary", agent="gary"):
    from urllib.parse import quote
    status, page, _ = api(who, "GET", f"/api/v2/agents/{agent}/brain/page?path={quote(path)}")
    assert status == 200
    return page


def _save(api, page, text, who="u-gary", agent="gary", **extra):
    return api(who, "PUT", f"/api/v2/agents/{agent}/brain/page",
               {"path": page["path"], "text": text, "base_text": page["text"], "base_version": page["version"], **extra})


def test_a_save_from_the_version_opened_is_written(api, brains):
    page = _open(api)
    assert page["key"] is False and page["agent_managed"] is False and page["last_by"] is None
    status, out, _ = _save(api, page, page["text"] + "- two\n")
    assert status == 200 and out["ok"] and "merged" not in out
    assert (brains.roots["gary"] / QUOTES).read_text() == page["text"] + "- two\n"
    assert out["version"] == b.version_of(page["text"] + "- two\n")
    # the next save starts from that version
    again = {**page, "text": page["text"] + "- two\n", "version": out["version"]}
    assert _save(api, again, again["text"] + "- three\n")[0] == 200


def test_a_change_underneath_on_other_lines_is_merged(api, brains):
    page = _open(api)
    f = brains.roots["gary"] / QUOTES
    f.write_text(page["text"].replace("# Quotes", "# Quotes for the kitchen"))        # the agent, meanwhile
    status, out, _ = _save(api, page, page["text"] + "- mine\n")
    assert status == 200 and out["merged"] is True
    assert f.read_text() == out["text"] == page["text"].replace("# Quotes", "# Quotes for the kitchen") + "- mine\n"
    assert out["version"] == b.version_of(out["text"])
    # the title changed: the agent's page index is rebuilt; a plain autosave does not ask for that
    assert len(api.runtime.sbx_calls) == 1


def test_a_clash_is_409_with_both_sides_and_nothing_is_written(api, brains):
    page = _open(api)
    f = brains.roots["gary"] / QUOTES
    theirs = page["text"].replace("- one", "- one (the agent)")
    f.write_text(theirs)
    status, out, _ = _save(api, page, page["text"].replace("- one", "- one (me)"))
    assert status == 409 and out["error"] == "conflict"
    assert out["theirs_text"] == theirs and out["version"] == b.version_of(theirs)
    assert [p for p in out["parts"] if "mine" in p] == [
        {"mine": "- one (me)\n", "theirs": "- one (the agent)\n", "heading": "Summary", "line": 6, "nth": 1}]
    assert f.read_text() == theirs
    # the person picks "keep both": saved from the version they were shown
    both = "".join(p.get("text", p.get("mine", "") + p.get("theirs", "")) for p in out["parts"])
    status, done, _ = _save(api, {**page, "text": theirs, "version": out["version"]}, both)
    assert status == 200 and f.read_text() == both and "- one (me)\n- one (the agent)\n" in both


def test_old_screens_still_save_by_time_and_are_refused_when_the_page_changed(api, brains):
    page = _open(api)
    body = {"path": page["path"], "text": page["text"] + "- x\n", "modified": page["modified"]}
    assert api("u-gary", "PUT", "/api/v2/agents/gary/brain/page", body)[0] == 200
    status, out, _ = api("u-gary", "PUT", "/api/v2/agents/gary/brain/page", {**body, "modified": 1})
    assert status == 409 and out["error"] == "page_changed"
    # a base that is not the text it names is refused before anything is written
    status, out, _ = api("u-gary", "PUT", "/api/v2/agents/gary/brain/page",
                         {"path": page["path"], "text": "x", "base_text": "y", "base_version": "0" * 64})
    assert status == 400


def test_key_pages_can_be_changed_but_not_emptied(api, brains):
    (brains.roots["gary"] / "about-me.md").write_text("# About me\n\n- Short answers, please.\n")
    page = _open(api, "about-me.md")
    assert page["key"] is True
    for empty in ("", "# About me\n", "\n\n   \n# About me\n\n"):
        status, out, _ = _save(api, page, empty)
        assert status == 400 and out["error"] == "key_page"
    assert (brains.roots["gary"] / "about-me.md").read_text() == "# About me\n\n- Short answers, please.\n"
    assert _save(api, page, "# About me\n\n- Long answers.\n")[0] == 200


def test_inbox_and_daily_pages_are_editable_and_say_the_agent_writes_there_too(api, brains):
    page = _open(api, "daily/2026-12-01.md")
    assert page["agent_managed"] is True and page["key"] is False
    assert _save(api, page, page["text"] + "- by hand\n")[0] == 200


def test_each_persons_save_is_in_the_history_under_their_name(api, brains):
    root = _with_history(brains, "household")
    page = _open(api, QUOTES, agent="household")
    status, out, _ = _save(api, page, page["text"] + "- Gary was here\n", agent="household")
    assert status == 200
    assert _git(root, "log", "-1", "--format=%an|%s").strip() == f"Gary|Edited in Logos by Gary: {QUOTES}"
    assert _git(root, "status", "--porcelain").strip() == ""
    # autosave: his next save of the same page joins that change instead of making one per pause in typing
    page2 = {**page, "text": page["text"] + "- Gary was here\n", "version": out["version"]}
    status, out2, _ = _save(api, page2, page2["text"] + "- and again\n", agent="household")
    assert status == 200 and _git(root, "rev-list", "--count", "HEAD").strip() == "2"
    # someone else's save is a change of its own, under her name
    page3 = _open(api, QUOTES, who="u-bela", agent="household")
    assert page3["last_by"] == "Gary"
    assert _save(api, page3, page3["text"] + "- Béla too\n", who="u-bela", agent="household")[0] == 200
    assert _git(root, "log", "--format=%an").split() == ["Béla", "Gary", "agent"]
    status, hist, _ = api("u-gary", "GET", f"/api/v2/agents/household/brain/history?path={QUOTES}")
    assert status == 200 and [(c["who"], c["added"]) for c in hist["changes"]] == [("Béla", 1), ("Gary", 2), ("agent", 6)]
    # an earlier version, to look at or restore
    old = hist["changes"][-1]["rev"]
    status, was, _ = api("u-gary", "GET", f"/api/v2/agents/household/brain/page?path={QUOTES}&rev={old}")
    assert status == 200 and was["text"] == PAGES[QUOTES] and was["rev"] == old
    assert api("u-gary", "GET", f"/api/v2/agents/household/brain/page?path={QUOTES}&rev=nothex")[0] == 404
    assert api("u-gary", "GET", f"/api/v2/agents/household/brain/page?path={QUOTES}&rev=abcdef1")[0] == 404
    # looking at an old version does not count as opening the page (Recent)
    recent = json.loads(api.db.settings["u-gary"]["ui_prefs"])["brain_recent"]["household"]
    assert recent == [QUOTES]


def test_a_brain_with_no_history_saves_and_has_an_empty_history(api, brains):
    page = _open(api)
    assert _save(api, page, page["text"] + "- y\n")[0] == 200
    assert api("u-gary", "GET", f"/api/v2/agents/gary/brain/history?path={QUOTES}")[1] == {"path": QUOTES, "changes": []}


def test_an_open_editor_leaves_a_note_for_the_agent_and_closing_removes_it(api, brains):
    root = _with_history(brains)
    marks = root / ".logos-editing"
    assert api("u-gary", "POST", "/api/v2/agents/gary/brain/editing", {"path": QUOTES, "open": True})[1] == {"ok": True}
    notes = [p for p in marks.iterdir() if p.suffix == ".txt"]
    assert len(notes) == 1 and notes[0].read_text().startswith(QUOTES + "  (open in Logos by Gary")
    assert (marks / ".gitignore").read_text() == "*\n"
    page = _open(api)
    _save(api, page, page["text"] + "- z\n")                       # a save renews it
    assert _git(root, "status", "--porcelain").strip() == ""          # never part of the brain's history
    assert "logos-editing" not in json.dumps(api("u-gary", "GET", "/api/v2/agents/gary/brain")[1])   # nor listed
    api("u-gary", "POST", "/api/v2/agents/gary/brain/editing", {"path": QUOTES, "open": False})
    assert not [p for p in marks.iterdir() if p.suffix == ".txt"]
    # old notes go by themselves
    stale = marks / "0000000000000000.txt"
    stale.write_text("x")
    os.utime(stale, (1, 1))
    api("u-gary", "POST", "/api/v2/agents/gary/brain/editing", {"path": "README.md", "open": True})
    assert not stale.exists()
    assert api("u-gary", "POST", "/api/v2/agents/gary/brain/editing", {"path": "../x.md"})[0] == 400


def test_a_new_page_goes_in_any_folder_under_the_persons_name(api, brains):
    root = _with_history(brains)
    status, made, _ = api("u-gary", "POST", "/api/v2/agents/gary/brain/page", {"folder": "projects/House/Kitchen refit", "title": "Tiles"})
    assert status == 200 and made["path"] == "projects/House/Kitchen refit/Tiles.md"
    assert (root / made["path"]).read_text() == "# Tiles\n\n"
    assert _git(root, "log", "-1", "--format=%an").strip() == "Gary"
    for bad in (".trash", "../x", "projects/.hidden"):
        assert api("u-gary", "POST", "/api/v2/agents/gary/brain/page", {"folder": bad, "title": "X"})[0] == 400


@pytest.mark.parametrize("method,path", [
    ("POST", "/api/v2/agents/gary/brain/editing"), ("GET", "/api/v2/agents/gary/brain/history?path=README.md"),
    ("GET", "/api/v2/agents/gary/brain/page?path=README.md&rev=abcdef1")])
def test_editing_someone_elses_brain_is_a_404(api, method, path):
    for who in ("u-bela", "u-admin"):
        assert api(who, method, path, {"path": "README.md", "open": True})[0] == 404
    assert not [c for c in api.docker.calls if c[:2] in (["docker", "exec"], ["docker", "run"])]


# ── 7 Dec review ────────────────────────────────────────────────────────────────

def test_a_cut_through_an_accent_does_not_break_search_changes_or_reading(api, brains):
    root = _with_history(brains)
    # "é" across byte 160 (a search's line) and byte 200 (a change's line): `cut -c` counts bytes
    (root / "people/Sam Rivers.md").write_text("# Sam Rivers\n\n" + "a" * 159 + "é suite\n" + "c" * 198 + "é suite\n")
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "sam")
    status, body, _ = api("u-gary", "GET", "/api/v2/agents/gary/brain/search?q=suite")
    assert status == 200 and body["hits"][0]["path"] == "people/Sam Rivers.md"
    status, body, _ = api("u-gary", "GET", "/api/v2/agents/gary/brain/changes")
    assert status == 200 and body["changes"][0]["path"] == "people/Sam Rivers.md"
    assert _open(api, "people/Sam Rivers.md")["text"].endswith("é suite\n")


def test_a_page_with_an_accented_name_has_its_changes_history_and_one_autosave_commit(api, brains):
    root = _with_history(brains)
    path = "people/Béla.md"
    (root / path).write_text("# Béla\n")
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "bela")
    status, body, _ = api("u-gary", "GET", "/api/v2/agents/gary/brain/changes")
    assert status == 200 and path in [c["path"] for c in body["changes"]]
    page = _open(api, path)
    status, out, _ = _save(api, page, page["text"] + "- one\n")
    page2 = {**page, "text": page["text"] + "- one\n", "version": out["version"]}
    assert _save(api, page2, page2["text"] + "- two\n")[0] == 200
    assert _git(root, "rev-list", "--count", "HEAD").strip() == "3"              # the two saves are one change
    from urllib.parse import quote
    status, hist, _ = api("u-gary", "GET", f"/api/v2/agents/gary/brain/history?path={quote(path)}")
    assert status == 200 and {c["path"] for c in hist["changes"]} == {path}


def test_a_clash_on_a_crlf_page_can_be_resolved(api, brains):
    f = brains.roots["gary"] / QUOTES
    f.write_bytes(PAGES[QUOTES].replace("\n", "\r\n").encode())
    page = _open(api)
    assert page["text"] == PAGES[QUOTES]
    f.write_bytes(PAGES[QUOTES].replace("- one", "- one (the agent)").replace("\n", "\r\n").encode())
    status, out, _ = _save(api, page, page["text"].replace("- one", "- one (me)"))
    assert status == 409 and out["version"] == b.version_of(out["theirs_text"])
    status, done, _ = _save(api, {**page, "text": out["theirs_text"], "version": out["version"]},
                            out["theirs_text"].replace("- one (the agent)", "- one (both)"))
    assert status == 200 and "- one (both)" in f.read_text()


# ── delete, the Deleted list, restore, tabs (Brain tabs, phase 1, 13 Dec) ──────────────────────────────────────

WORKTOPS = "projects/House/Kitchen refit/Worktops.md"
TIMELINE = "projects/House/Kitchen refit/Timeline.md"
B = "/api/v2/agents/gary/brain"


def _delete(api, path, who="u-gary", agent="gary", force=False):
    from urllib.parse import quote
    return api(who, "DELETE", f"/api/v2/agents/{agent}/brain/page?path={quote(path)}{'&force=1' if force else ''}")


def _deleted(api, who="u-gary", agent="gary"):
    status, out, _ = api(who, "GET", f"/api/v2/agents/{agent}/brain/deleted")
    assert status == 200
    return out["pages"]


def test_a_delete_is_in_the_history_under_the_persons_name_and_empties_parent_folders(api, brains):
    root = _with_history(brains)
    status, out, _ = _delete(api, "projects/Garden shed.md")
    assert status == 200 and out["ok"] and out["title"] == "Garden shed" and out["path"] == "projects/Garden shed.md"
    assert not (root / "projects/Garden shed.md").exists()
    assert _git(root, "log", "-1", "--format=%an|%s").strip() == "Gary|Deleted in Logos by Gary: projects/Garden shed.md"
    assert _git(root, "rev-parse", "HEAD").strip() == out["rev"] and _git(root, "rev-parse", "HEAD^").strip() == out["last_rev"]
    assert _git(root, "status", "--porcelain").strip() == ""
    # the last folder page goes: its empty folders go with it, a key folder stays
    for p in ("people/Sam Rivers.md",):
        assert _delete(api, p)[0] == 200
    assert (root / "people").is_dir()
    for p in ("projects/House/Kitchen refit/Quotes.md", TIMELINE, WORKTOPS):
        assert _delete(api, p)[0] == 200
    assert not (root / "projects/House/Kitchen refit").exists() and (root / "projects/House/Empty folder").is_dir()
    assert (root / "projects").is_dir()


def test_what_the_agent_changed_since_its_last_commit_is_kept_as_the_last_version(api, brains):
    root = _with_history(brains)
    (root / WORKTOPS).write_text("Oak, not quartz.\n\nThe agent added this just now.\n")        # not committed yet
    status, out, _ = _delete(api, WORKTOPS)
    assert status == 200
    assert _git(root, "show", f"{out['last_rev']}:{WORKTOPS}") == "Oak, not quartz.\n\nThe agent added this just now.\n"
    assert _git(root, "log", "-2", "--format=%an|%s").splitlines() == [f"Gary|Deleted in Logos by Gary: {WORKTOPS}", "agent|Brain update before a delete"]


@pytest.mark.parametrize("path,error", [("README.md", "key_page"), ("about-me.md", "key_page"), ("files/photo.md", "vault_note")])
def test_key_pages_and_vault_notes_are_not_deleted(api, brains, path, error):
    root = brains.roots["gary"]
    (root / "files").mkdir(exist_ok=True)
    (root / "files/photo.md").write_text("# Photo\n")
    (root / "about-me.md").write_text("# About me\n")
    _with_history(brains)
    status, out, _ = _delete(api, path)
    assert status == 400 and out["error"] == error
    assert (root / path).exists() and _git(root, "log", "--format=%s").strip() == "seed"


@pytest.mark.parametrize("path", ["../x.md", ".trash/old.md", "projects/.hidden/x.md", "x.txt", ""])
def test_a_hidden_or_outside_path_is_refused(api, brains, path):
    _with_history(brains)
    assert _delete(api, path)[0] == 400


def test_a_missing_page_is_404_and_someone_elses_brain_is_404_even_for_the_admin(api, brains):
    _with_history(brains)
    assert _delete(api, "projects/Nothing.md")[0] == 404
    for who in ("u-bela", "u-admin"):
        assert _delete(api, "projects/Garden shed.md", who=who)[0] == 404
        assert api(who, "GET", f"{B}/deleted")[0] == 404
        assert api(who, "POST", f"{B}/restore", {"path": "x.md", "rev": "abcdef1"})[0] == 404
        assert api(who, "PUT", f"{B}/tabs", {"panes": [["README.md"]], "active": [0]})[0] == 404
    assert (brains.roots["gary"] / "projects/Garden shed.md").exists()


def test_any_household_member_may_delete_from_the_household_brain(api, brains):
    root = _with_history(brains, "household")
    status, out, _ = _delete(api, "projects/Garden shed.md", who="u-bela", agent="household")
    assert status == 200
    assert _git(root, "log", "-1", "--format=%an").strip() == "Béla"
    assert _delete(api, "people/Sam Rivers.md", who="u-gary", agent="household")[0] == 200


def test_another_persons_fresh_editing_note_is_a_409_with_their_name_and_force_deletes(api, brains):
    root = _with_history(brains, "household")
    assert api("u-bela", "POST", "/api/v2/agents/household/brain/editing", {"path": WORKTOPS, "open": True})[1] == {"ok": True}
    status, out, _ = _delete(api, WORKTOPS, agent="household")
    assert status == 409 and out["error"] == "being_edited" and out["who"] == "Béla"
    assert (root / WORKTOPS).exists()
    status, out, _ = _delete(api, WORKTOPS, agent="household", force=True)
    assert status == 200 and not (root / WORKTOPS).exists()
    assert not [p for p in (root / ".logos-editing").iterdir() if p.suffix == ".txt"]        # the note went with it


def test_ones_own_or_an_old_editing_note_does_not_block(api, brains):
    root = _with_history(brains)
    api("u-gary", "POST", f"{B}/editing", {"path": WORKTOPS, "open": True})
    assert _delete(api, WORKTOPS)[0] == 200
    api("u-gary", "POST", f"{B}/editing", {"path": TIMELINE, "open": True})
    api("u-bela", "POST", "/api/v2/agents/household/brain/editing", {"path": "projects/Garden shed.md", "open": True})
    note = next((root / ".logos-editing").glob("*.txt"))
    note.write_text(f"{TIMELINE}  (open in Logos by Béla: leave it alone, use the inbox)\n")
    os.utime(note, (time_ago(600), time_ago(600)))
    assert _delete(api, TIMELINE)[0] == 200


def time_ago(seconds):
    import time
    return time.time() - seconds


def test_a_busy_git_is_503_and_nothing_is_deleted(api, brains):
    root = _with_history(brains)
    (root / ".git/index.lock").write_text("")
    status, out, _ = _delete(api, WORKTOPS)
    assert status == 503 and out["error"] == "busy"
    assert (root / WORKTOPS).exists()


def test_a_brain_without_history_refuses_a_delete(api, brains):
    status, out, _ = _delete(api, WORKTOPS)
    assert status == 400 and out["error"] == "no_history"
    assert (brains.roots["gary"] / WORKTOPS).exists()


def test_the_deleted_list_is_thirty_days_newest_first_and_has_what_the_agent_removed(api, brains):
    root = _with_history(brains)
    assert _deleted(api) == []
    # a deletion older than 30 days (backdated, before the others)
    env = {**os.environ, "GIT_AUTHOR_DATE": "2026-01-01T10:00:00", "GIT_COMMITTER_DATE": "2026-01-01T10:00:00"}
    subprocess.run(["git", "rm", "-q", "people/Sam Rivers.md"], cwd=root, check=True, env=env)
    subprocess.run(["git", "-c", "user.name=Old", "-c", "user.email=o@l", "commit", "-qm", "old"], cwd=root, check=True, env=env)
    assert _deleted(api) == []
    _delete(api, WORKTOPS)
    _delete(api, "projects/Garden shed.md")
    (root / TIMELINE).unlink()                                    # the agent removes a page and commits it
    _git(root, "add", "-A"); _git(root, "commit", "-qm", "agent tidy")
    pages = _deleted(api)
    assert [p["path"] for p in pages] == [TIMELINE, "projects/Garden shed.md", WORKTOPS]
    assert [p["who"] for p in pages] == ["agent", "Gary", "Gary"]
    assert [p["title"] for p in pages] == ["Timeline", "Garden shed", "Worktops"]      # Worktops has no heading: its file name
    assert pages[1]["folder"] == "projects" and pages[1]["rev"] and pages[1]["last_rev"] and pages[1]["when"] > 0
    # deleted twice: once, the latest
    (root / WORKTOPS).write_text("Oak again.\n")
    _git(root, "add", "-A"); _git(root, "commit", "-qm", "back")
    b.forget("gary")
    assert WORKTOPS not in [p["path"] for p in _deleted(api)]                       # it is back: not listed
    b.forget("gary")
    assert _delete(api, WORKTOPS)[0] == 200
    again = [p["path"] for p in _deleted(api)]
    assert again.count(WORKTOPS) == 1 and again[0] == WORKTOPS


def test_restore_brings_back_the_exact_last_text_under_the_persons_name(api, brains):
    root = _with_history(brains)
    (root / TIMELINE).write_text("# Timeline\n\nNew since the last commit.\n")
    status, out, _ = _delete(api, TIMELINE)
    status, was, _ = api("u-gary", "GET", f"{B}/page?path={TIMELINE}&rev={out['last_rev']}".replace(" ", "%20"))
    assert status == 200 and was["text"] == "# Timeline\n\nNew since the last commit.\n"
    _with_history(brains, "household")
    status, back, _ = api("u-bela", "POST", "/api/v2/agents/household/brain/restore", {"path": TIMELINE, "rev": out["rev"]})
    assert status == 404                                                                # (another brain: that rev is not its deletion)
    status, back, _ = api("u-gary", "POST", f"{B}/restore", {"path": TIMELINE, "rev": out["rev"]})
    assert status == 200 and back["path"] == TIMELINE
    assert (root / TIMELINE).read_text() == "# Timeline\n\nNew since the last commit.\n"
    assert _git(root, "log", "-1", "--format=%an|%s").strip() == f"Gary|Restored in Logos by Gary: {TIMELINE}"
    assert _git(root, "status", "--porcelain").strip() == ""
    assert TIMELINE not in [p["path"] for p in _deleted(api)]
    assert TIMELINE in [p["path"] for p in api("u-gary", "GET", B)[1]["pages"]]


def test_a_restore_recreates_the_folders_a_delete_removed(api, brains):
    root = _with_history(brains)
    for p in ("projects/House/Kitchen refit/Quotes.md", TIMELINE):
        _delete(api, p)
    out = _delete(api, WORKTOPS)[1]
    assert not (root / "projects/House/Kitchen refit").exists()
    assert api("u-gary", "POST", f"{B}/restore", {"path": WORKTOPS, "rev": out["rev"]})[0] == 200
    assert (root / WORKTOPS).read_text() == PAGES[WORKTOPS]


def test_a_restore_over_a_page_that_is_there_again_is_409_and_a_wrong_rev_is_404(api, brains):
    root = _with_history(brains)
    out = _delete(api, WORKTOPS)[1]
    (root / WORKTOPS).write_text("A new page at the old name.\n")
    status, body, _ = api("u-gary", "POST", f"{B}/restore", {"path": WORKTOPS, "rev": out["rev"]})
    assert status == 409 and body["error"] == "exists"
    assert (root / WORKTOPS).read_text() == "A new page at the old name.\n"
    other = _delete(api, "projects/Garden shed.md")[1]
    for rev in (out["last_rev"], other["rev"], "nothex", "abcdef1", ""):                 # not a deletion of THIS path
        status, body, _ = api("u-gary", "POST", f"{B}/restore", {"path": TIMELINE, "rev": rev})
        assert status in (404, 400)
    assert api("u-gary", "POST", f"{B}/restore", {"path": "../x.md", "rev": other["rev"]})[0] == 400


def test_delete_and_restore_are_audited_drop_the_listing_and_rebuild_the_agents_index(api, brains):
    _with_history(brains)
    api("u-gary", "GET", B)                                               # the listing is kept a moment
    out = _delete(api, WORKTOPS)[1]
    assert WORKTOPS not in [p["path"] for p in api("u-gary", "GET", B)[1]["pages"]]
    assert [n for n, _ in api.runtime.sbx_calls] == ["gary"] and "brain_index.py" in api.runtime.sbx_calls[0][1]
    api("u-gary", "POST", f"{B}/restore", {"path": WORKTOPS, "rev": out["rev"]})
    assert WORKTOPS in [p["path"] for p in api("u-gary", "GET", B)[1]["pages"]]
    assert len(api.runtime.sbx_calls) == 2
    rows = [(a[1], k.get("target_type"), k.get("target_id")) for a, k in api.db.audit]
    assert ("brain_page_delete", "brain_page", f"gary:{WORKTOPS}") in rows
    assert ("brain_page_restore", "brain_page", f"gary:{WORKTOPS}") in rows


def test_a_paths_with_odd_characters_survives_a_round_trip(api, brains):
    root = _with_history(brains)
    path = "people/Béla's $notes `x`.md"
    (root / path).write_text("# Béla's notes\n")
    _git(root, "add", "-A"); _git(root, "commit", "-qm", "odd")
    out = _delete(api, path)[1]
    assert not (root / path).exists()
    assert [p["path"] for p in _deleted(api)] == [path] and _deleted(api)[0]["title"] == "Béla's notes"
    assert api("u-gary", "POST", f"{B}/restore", {"path": path, "rev": out["rev"]})[0] == 200
    assert (root / path).read_text() == "# Béla's notes\n"


def test_tabs_are_checked_kept_with_the_login_and_come_back_in_the_shelf(api):
    ok = dashboard_api._pref_ok
    good = {"gary": {"panes": [["README.md", "projects/Trip.md"]], "active": [1], "focus": 0}}
    assert ok("brain_tabs", good) and brain_api.tabs_ok(good)
    assert ok("brain_tabs", {"gary": {"panes": [["a.md"], ["b.md"]], "active": [0, 0], "focus": 1}})
    assert not ok("brain_tabs", {"gary": {"panes": [["../x.md"]], "active": [0]}})
    assert not ok("brain_tabs", {"gary": {"panes": [[f"p{i}.md" for i in range(9)]], "active": [0]}})        # more than 8
    assert not ok("brain_tabs", {"gary": {"panes": [["a.md"], ["b.md"], ["c.md"]], "active": [0, 0, 0]}})    # more than 2 panes
    assert not ok("brain_tabs", {"gary": {"panes": [["a.md", "a.md"]], "active": [0]}})
    assert not ok("brain_tabs", {"gary": {"panes": [["a.md"]], "active": [3]}})
    assert not ok("brain_tabs", {"gary": {"panes": [["a.md"]], "active": [0], "focus": 1}})
    assert not ok("brain_tabs", {"Gary!": good["gary"]}) and not ok("brain_tabs", [])
    assert api("u-gary", "GET", f"{B}/shelf")[1]["tabs"] is None
    status, out, _ = api("u-gary", "PUT", f"{B}/tabs", {"panes": [["README.md", "projects/Trip.md"]], "active": [1], "focus": 0})
    assert status == 200 and out == {"ok": True}
    assert api("u-gary", "GET", f"{B}/shelf")[1]["tabs"] == {"panes": [["README.md", "projects/Trip.md"]], "active": [1], "focus": 0}
    assert api("u-bela", "GET", "/api/v2/agents/household/brain/shelf")[1]["tabs"] is None             # per person
    for bad in ({"panes": [["../x.md"]], "active": [0]}, {"panes": [[f"p{i}.md" for i in range(9)]], "active": [0]},
                {"panes": [["a.md"]] * 3, "active": [0, 0, 0]}, {"panes": "x", "active": [0]}):
        assert api("u-gary", "PUT", f"{B}/tabs", bad)[0] == 400
    assert api("u-gary", "PUT", f"{B}/tabs", {"panes": [[]], "active": [0]})[0] == 200               # none open: forgotten
    assert api("u-gary", "GET", f"{B}/shelf")[1]["tabs"] is None


def test_deleting_a_page_takes_it_from_the_persons_tabs(api, brains):
    _with_history(brains)
    api("u-gary", "PUT", f"{B}/tabs", {"panes": [[WORKTOPS, TIMELINE]], "active": [0]})
    assert _delete(api, WORKTOPS)[0] == 200
    assert api("u-gary", "GET", f"{B}/shelf")[1]["tabs"] == {"panes": [[TIMELINE]], "active": [0], "focus": 0}
