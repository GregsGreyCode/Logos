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

USERS = {"u-greg": {"username": "greg", "display_name": "Greg"}, "u-bere": {"username": "bere", "display_name": "Béré"},
         "u-admin": {"username": "admin", "display_name": "Admin", "role": "admin"}}
DEFS = {
    "greg": {"display_name": "Greg's agent", "owners": ["greg"], "model": {"default": "m"}},
    "household": {"display_name": "Household agent", "owners": ["greg", "bere"], "model": {"default": "m"}},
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
            return self.sh(name.removeprefix(b.READER_PREFIX), argv[-1], env, input)
        if argv[:3] == ["docker", "run", "--rm"]:
            vol = argv[argv.index("-v") + 1].split(":")[0].removeprefix("logos-brain-")
            env = dict(argv[i + 1].split("=", 1) for i, a in enumerate(argv) if a == "-e")
            return self.sh(vol, argv[-1], env, input)
        return Completed(0, "", "")

    def sh(self, agent, script, env, input):
        root = str(self.roots[agent])
        script = script.replace("/v", root).replace("chown 10000:10000", "true")
        p = subprocess.run(["sh", "-c", script], input=input, text=True, capture_output=True,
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
    for agent in ("greg", "household"):
        roots[agent] = tmp_path / agent
        roots[agent].mkdir()
        make_brain(roots[agent])
    b.forget("greg"), b.forget("household")
    yield FakeDocker(roots)
    b.forget("greg"), b.forget("household")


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
    d = b.list_index(Runtime(brains), "greg")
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
    b.list_index(rt, "greg")
    b.read_page(rt, "greg", "README.md")
    b.search(rt, "greg", "quotes")
    starts = [c for c in brains.calls if c[:3] == ["docker", "run", "-d"]]
    execs = [c for c in brains.calls if c[:2] == ["docker", "exec"]]
    assert len(starts) == 1 and "logos-brainfs-greg" in starts[0]
    assert len(execs) >= 4                                     # the first failed (no reader yet), then each call
    assert not [c for c in brains.calls if c[:3] == ["docker", "run", "--rm"]]     # no container per call
    # the reader went away (idle): started again on the next call
    brains.up.clear(); b.forget("greg")
    b.list_index(rt, "greg")
    assert len([c for c in brains.calls if c[:3] == ["docker", "run", "-d"]]) == 2


def test_the_listing_is_kept_a_moment_and_dropped_on_a_write(brains):
    rt = Runtime(brains)
    v1 = b.list_index(rt, "greg")["version"]
    n = len(brains.calls)
    assert b.list_index(rt, "greg")["version"] == v1 and len(brains.calls) == n        # cached
    page = b.read_page(rt, "greg", "projects/Garden shed.md")
    b.write_page(rt, "greg", "projects/Garden shed.md", "# Garden shed\n\nNew roof.\n", page["modified"])
    assert b.list_index(rt, "greg")["version"] != v1


def test_without_a_reader_it_still_reads_the_old_way(brains):
    brains.can_start = False
    page = b.read_page(Runtime(brains), "greg", "README.md")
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
            b.read_page(rt, "greg", bad)
    with pytest.raises(b.PageMissing):
        b.read_page(rt, "greg", "projects/Nothing.md")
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
    out = b.backlinks(Runtime(brains), "greg", "projects/House/Kitchen refit/Quotes.md")
    assert [l["path"] for l in out["links"]] == ["daily/2026-12-01.md", "README.md", "projects/House/Kitchen refit/Timeline.md"]
    assert "Builder C" in out["links"][0]["context"]
    # the garden page only says the word; a hidden page's link and an external link do not count
    assert "projects/Garden shed.md" not in [l["path"] for l in out["links"]]


# ── the endpoints ────────────────────────────────────────────────────────────

def test_listing_has_an_etag_and_answers_304_when_nothing_changed(api):
    status, body, headers = api("u-greg", "GET", "/api/v2/agents/greg/brain")
    assert status == 200 and "changes" not in body
    tag = headers["ETag"]
    assert tag == f'"{body["version"]}"' and "no-cache" in headers["Cache-Control"]
    status, body, _ = api("u-greg", "GET", "/api/v2/agents/greg/brain", headers={"If-None-Match": tag})
    assert status == 304 and body is None
    assert api("u-greg", "GET", "/api/v2/agents/greg/brain", headers={"If-None-Match": '"old"'})[0] == 200


def test_changes_page_backlinks_and_search_answer(api):
    status, body, _ = api("u-greg", "GET", "/api/v2/agents/greg/brain/changes")
    assert status == 200 and body["changes"] == [] and len(body["conflicts"]) == 1         # not a git repo here
    status, page, _ = api("u-greg", "GET", "/api/v2/agents/greg/brain/page?path=projects/House/Kitchen%20refit/Quotes.md")
    assert status == 200 and page["folder"] == "projects/House/Kitchen refit" and page["title"] == "Quotes"
    assert api("u-greg", "GET", "/api/v2/agents/greg/brain/page?path=nope/x.md")[0] == 404
    status, links, _ = api("u-greg", "GET", "/api/v2/agents/greg/brain/backlinks?path=projects/House/Kitchen%20refit/Quotes.md")
    assert status == 200 and len(links["links"]) == 3
    status, hits, _ = api("u-greg", "GET", "/api/v2/agents/greg/brain/search?q=oak")
    assert status == 200 and [h["path"] for h in hits["hits"]] == ["projects/House/Kitchen refit/Worktops.md"]
    assert hits["hits"][0]["title"] == "Worktops" and hits["hits"][0]["folder"] == "projects/House/Kitchen refit"


def test_pins_and_recent_are_kept_per_login(api):
    assert api("u-greg", "GET", "/api/v2/agents/household/brain/shelf")[1] == {"pins": [], "recent": []}
    assert api("u-greg", "PUT", "/api/v2/agents/household/brain/pins", {"path": "README.md", "pinned": True})[1] == {"pins": ["README.md"]}
    api("u-greg", "PUT", "/api/v2/agents/household/brain/pins", {"path": "projects/House/", "pinned": True})
    api("u-greg", "GET", "/api/v2/agents/household/brain/page?path=people/Sam%20Rivers.md")
    api("u-greg", "GET", "/api/v2/agents/household/brain/page?path=README.md")
    api("u-greg", "GET", "/api/v2/agents/household/brain/page?path=people/Sam%20Rivers.md")
    assert api("u-greg", "GET", "/api/v2/agents/household/brain/shelf")[1] == {
        "pins": ["README.md", "projects/House/"], "recent": ["people/Sam Rivers.md", "README.md"]}
    # the other member of the household has her own; his brain's are apart from the household's
    assert api("u-bere", "GET", "/api/v2/agents/household/brain/shelf")[1] == {"pins": [], "recent": []}
    assert api("u-greg", "GET", "/api/v2/agents/greg/brain/shelf")[1] == {"pins": [], "recent": []}
    api("u-greg", "PUT", "/api/v2/agents/household/brain/pins", {"path": "README.md", "pinned": False})
    assert api("u-greg", "GET", "/api/v2/agents/household/brain/shelf")[1]["pins"] == ["projects/House/"]
    # changing an option in Settings keeps them (they are valid prefs)
    assert api("u-greg", "PUT", "/api/v2/me/prefs", {"motion": "calm"})[0] == 200
    assert api("u-greg", "GET", "/api/v2/agents/household/brain/shelf")[1]["pins"] == ["projects/House/"]
    for bad in ("../x.md", ".git/", "x.txt", "", "/"):
        assert api("u-greg", "PUT", "/api/v2/agents/household/brain/pins", {"path": bad, "pinned": True})[0] == 400


@pytest.mark.parametrize("method,path", [
    ("GET", "/api/v2/agents/greg/brain"), ("GET", "/api/v2/agents/greg/brain/changes"),
    ("GET", "/api/v2/agents/greg/brain/page?path=README.md"), ("GET", "/api/v2/agents/greg/brain/search?q=quotes"),
    ("GET", "/api/v2/agents/greg/brain/backlinks?path=README.md"), ("GET", "/api/v2/agents/greg/brain/shelf"),
    ("PUT", "/api/v2/agents/greg/brain/pins"), ("PUT", "/api/v2/agents/greg/brain/page"),
    ("POST", "/api/v2/agents/greg/brain/page")])
def test_someone_elses_brain_is_a_404_even_for_the_admin(api, method, path):
    body = {"path": "README.md", "pinned": True, "text": "x", "modified": 1, "folder": "projects", "title": "X"}
    for who in ("u-bere", "u-admin"):
        assert api(who, method, path, body)[0] == 404
    assert not [c for c in api.docker.calls if c[:2] in (["docker", "exec"], ["docker", "run"])]   # nothing was read
    assert api.db.settings.get("u-bere") is None


def test_a_save_through_logos_rebuilds_the_agents_index_soon(api):
    page = api("u-greg", "GET", "/api/v2/agents/greg/brain/page?path=projects/Garden%20shed.md")[1]
    status, out, _ = api("u-greg", "PUT", "/api/v2/agents/greg/brain/page",
                         {"path": page["path"], "text": "# Garden shed\n\nNew roof.\n", "modified": page["modified"]})
    assert status == 200 and out["version"] == b.version_of("# Garden shed\n\nNew roof.\n")
    assert [n for n, _ in api.runtime.sbx_calls] == ["greg"]
    assert "brain_index.py" in api.runtime.sbx_calls[0][1]
    status, made, _ = api("u-greg", "POST", "/api/v2/agents/greg/brain/page", {"folder": "topics", "title": "Wine"})
    assert status == 200 and made["path"] == "topics/Wine.md"
    assert len(api.runtime.sbx_calls) == 2
    # the new page is in the very next listing (the gateway's copy was dropped)
    assert "topics/Wine.md" in [p["path"] for p in api("u-greg", "GET", "/api/v2/agents/greg/brain")[1]["pages"]]


def test_pins_pref_is_checked():
    ok = dashboard_api._pref_ok
    assert ok("brain_pins", {"greg": ["README.md", "projects/House/"]})
    assert not ok("brain_pins", {"greg": ["../x.md"]})
    assert not ok("brain_pins", {"Greg!": ["README.md"]})
    assert not ok("brain_recent", {"greg": ["README.md", "README.md"]})
    assert not ok("brain_pins", ["README.md"])


def test_this_weeks_changes_come_from_the_brains_history(brains):
    root = brains.roots["greg"]
    g = lambda *a: subprocess.run(["git", "-c", "user.email=a@b.c", "-c", "user.name=agent", *a], cwd=root,   # noqa: E731
                                  capture_output=True, check=True)
    g("init", "-q", "."); g("add", "-A"); g("commit", "-qm", "seed")
    (root / "people/Sam Rivers.md").write_text("# Sam Rivers\n\n- Birthday is **3 June**\n")
    g("add", "-A"); g("commit", "-qm", "sam")
    out = b.list_changes(Runtime(brains), "greg")
    first = out["changes"][0]
    assert first["path"] == "people/Sam Rivers.md" and first["title"] == "Sam Rivers"
    assert first["summary"] == "Birthday is 3 June" and first["added"] == 3
    assert len(out["changes"]) <= 12 and out["conflicts"][0]["of"] == "projects/Trip.md"
