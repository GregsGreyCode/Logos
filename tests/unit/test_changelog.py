"""The changelog kept for good: changelog_book.py, changes_check.py's keeping, the reader's
POST /changelog, and the backfill (gateway/changelog_backfill.py)."""
import datetime
import importlib.util
import json
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from gateway import web_host as wh
from gateway import web_service as ws

JOBS = Path(__file__).resolve().parents[2] / "infra" / "agent-jobs"
D = datetime.date
TODAY = D(2026, 11, 26)                      # a Thursday
SUNDAY = D(2026, 11, 22)
POST = "**What changed today**\n\nLogos\n- Vault search finds photos by what is in them\n\nHomelab\n- Updated: Jellyfin 10.10.4"


def load(name):
    sys.path.insert(0, str(JOBS))
    try:
        spec = importlib.util.spec_from_file_location(name, JOBS / f"{name}.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        sys.modules[name] = mod
        return mod
    finally:
        sys.path.remove(str(JOBS))


cf = load("changes_facts")
book = load("changelog_book")
cc = load("changes_check")


# ── the book itself ──────────────────────────────────────────────────────

def test_a_post_is_kept_without_its_bold_heading_or_headings_of_its_own():
    assert book.clean_post(POST) == "Logos\n- Vault search finds photos by what is in them\n\nHomelab\n- Updated: Jellyfin 10.10.4"
    assert book.clean_post("[SILENT]") == "" and book.clean_post("  ") == ""
    assert book.clean_post("## sneaky\n- x") == "\\## sneaky\n- x"


def test_day_headings_round_trip():
    assert book.day_heading(TODAY) == "## Thursday 26 November 2026"
    assert book.parse_heading("## Thursday 26 November 2026") == TODAY
    assert book.parse_heading("## Older months") is None


def test_writing_a_day_again_replaces_it_and_days_stay_newest_first(tmp_path):
    assert book.write_brain(str(tmp_path), {D(2026, 11, 24): "Logos\n- one"}) == ["changelog/2026-11.md", book.POINTER]
    book.write_brain(str(tmp_path), {TODAY: "Logos\n- two"})
    assert book.write_brain(str(tmp_path), {TODAY: "Logos\n- two"}) == []            # the same again: nothing written
    book.write_brain(str(tmp_path), {TODAY: "Logos\n- two, better"})
    text = (tmp_path / "changelog" / "2026-11.md").read_text()
    assert text.startswith("# Changelog November 2026\n")
    assert text.count("## Thursday 26 November 2026") == 1 and "- two, better" in text and "- two\n" not in text
    assert text.index("26 November") < text.index("24 November")
    assert "changelog/" in (tmp_path / book.POINTER).read_text()


def test_the_brain_keeps_one_file_a_month(tmp_path):
    book.write_brain(str(tmp_path), {D(2026, 10, 31): "Logos\n- a", D(2026, 11, 1): "Logos\n- b"})
    assert sorted(p.name for p in (tmp_path / "changelog").iterdir()) == ["2026-10.md", "2026-11.md"]
    assert "- a" in (tmp_path / "changelog" / "2026-10.md").read_text()
    assert set(book.parse((tmp_path / "changelog" / "2026-11.md").read_text())) == {D(2026, 11, 1)}


def test_day_text_gathers_app_updates_and_marks_what_is_not_live():
    parts = [{"repo": "logos", "prs": [{"title": "feat: vault search", "live": False}],
              "commits": [{"title": "fix: chat button", "live": True}]},
             {"repo": "homelab", "prs": [{"title": "chore(deps): update jellyfin docker tag to v10.10.4", "author": "renovate[bot]"},
                                         {"title": "Update immich to 2.3.1", "author": "renovate[bot]"}],
              "commits": [{"title": "stack-update: rollback", "author": "someone"}]}]
    assert book.day_text(parts) == ("Logos\n- Vault search (not live yet)\n- Chat button\n\n"
                                    "Homelab\n- Stack-update: rollback\n- App updates: Jellyfin 10.10.4, Immich 2.3.1")


def test_changes_are_cut_into_days():
    parts = [{"repo": "homelab", "prs": [], "commits": [{"title": "b", "date": "2026-11-25T23:30:00Z"}]},
             {"repo": "logos", "prs": [{"title": "a", "merged_at": "2026-11-25T10:00:00Z"}], "commits": []}]
    days = book.split_days(parts, datetime.timezone.utc)
    assert list(days) == [D(2026, 11, 25)] and [p["repo"] for p in days[D(2026, 11, 25)]] == ["logos", "homelab"]
    later = book.split_days(parts, datetime.timezone(datetime.timedelta(hours=1)))
    assert set(later) == {D(2026, 11, 25), D(2026, 11, 26)}


def test_the_model_answer_is_read_from_hermes_run_file():
    doc = ("# Cron Job: changes-daily\n\n**Job ID:** j1\n**Prompt Characters:** 5\n## Prompt\n\nfacts\n\n"
           f"**Response Characters:** {len(POST)}\n## Response\n\n{POST}\n")
    assert book.response_of(doc) == POST
    assert book.response_of("# Cron Job: changes-daily\n\nScript gate returned `wakeAgent=false`") == ""


# ── Docmost ──────────────────────────────────────────────────────────────

class FakeDocmost:
    """Pages in one space: {id: {title, parent, content}}."""

    def __init__(self):
        self.pages = {"logos": {"title": "Logos", "parent": None, "content": ""},
                      "backlog": {"title": "Logos backlog", "parent": "logos", "content": "x"}}
        self.calls, self.n = [], 0

    def call(self, path, body):
        self.calls.append((path, body))
        if path == "/api/pages/info":
            p = self.pages[body["pageId"]]
            return {"data": {"id": body["pageId"], "spaceId": "s1", "parentPageId": p["parent"], "title": p["title"],
                             **({"content": p["content"]} if body.get("format") == "markdown" else {})}}
        if path == "/api/pages/sidebar-pages":
            items = [{"id": i, "title": p["title"]} for i, p in self.pages.items() if p["parent"] == body.get("pageId")]
            return {"data": {"items": items, "meta": {}}}
        if path == "/api/pages/create":
            self.n += 1
            pid = f"new{self.n}"
            self.pages[pid] = {"title": body["title"], "parent": body.get("parentPageId"), "content": ""}
            return {"data": {"id": pid}}
        if path == "/api/pages/update":
            assert body["operation"] == "replace" and body["format"] == "markdown"
            self.pages[body["pageId"]]["content"] = body["content"]
            return {}
        raise AssertionError(path)

    def writes(self):
        return [b["pageId"] for p, b in self.calls if p == "/api/pages/update"]


def test_the_docmost_page_is_made_beside_the_backlog_once_and_remembered():
    dm, kept = FakeDocmost(), []
    pages = book.DocmostBook(dm, beside="backlog", remember=kept.append, log=lambda m: None)
    assert pages.put({TODAY: "Logos\n- two"}, TODAY) == ["Changelog"]
    (pid,) = [i for i, p in dm.pages.items() if p["title"] == "Changelog"]
    assert dm.pages[pid]["parent"] == "logos" and kept == [pid]
    again = book.DocmostBook(dm, beside="backlog", log=lambda m: None)       # lost its memory: finds it by title
    assert again.put({TODAY: "Logos\n- two"}, TODAY) == [] and again.page == pid
    assert [p["title"] for p in dm.pages.values()].count("Changelog") == 1


def test_docmost_replaces_a_day_keeps_newest_first_and_moves_old_days_to_month_pages():
    dm = FakeDocmost()
    pages = book.DocmostBook(dm, beside="backlog", keep_days=30, log=lambda m: None)
    pages.put({D(2026, 11, 20): "Logos\n- a", D(2026, 9, 3): "Logos\n- old"}, TODAY)
    pages.put({TODAY: "Logos\n- b", D(2026, 11, 20): "Logos\n- a, again"}, TODAY)
    main = dm.pages[pages.page]["content"]
    assert main.count("20 November 2026") == 1 and "- a, again" in main
    assert main.index("26 November") < main.index("20 November") < main.index("## Older months")
    assert "Changelog 2026-09 (September 2026)" in main and "September 2026\n\n- old" not in main
    (month,) = [p for p in dm.pages.values() if p["title"] == "Changelog 2026-09"]
    assert month["parent"] == pages.page and "## Thursday 3 September 2026" in month["content"]
    dm.calls.clear()
    assert pages.put({TODAY: "Logos\n- b"}, TODAY) == [] and dm.writes() == []      # nothing new: nothing written


# ── keeping the day in the sandbox (changes_check.py) ────────────────────

def job(name, status="ok", when="2026-11-26T16:01:00+00:00", err=None):
    # The times are 16:01 on this machine's clock, the zone the check reads them in (an offset of +00:00 put the
    # run on the next day in a zone east of UTC+8, and the tests failed there).
    when = datetime.datetime.fromisoformat(when[:19]).astimezone().isoformat()
    return {"name": name, "id": name + "-id", "last_status": status, "last_run_at": when, "last_delivery_error": err}


def run_file(output, job_id, day, name, response):
    folder = output / job_id
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{day.isoformat()}_16-01-00.md").write_text(
        f"# Cron Job: {name}\n\n**Job ID:** {job_id}\n\n**Response Characters:** {len(response)}\n## Response\n\n{response}\n")


LOGOS = {"repo": "logos", "days": 1, "prs": [], "commits": [
    {"title": "feat: plain fallback line", "date": "2026-11-26T09:00:00Z", "live": True}]}


def fetch_for(days_seen=None):
    def fetch(e, repo, days):
        if days_seen is not None:
            days_seen.append((repo, days))
        return {"logos": LOGOS, "homelab": {"repo": "homelab", "prs": [], "commits": []}}[repo]
    return fetch


def test_the_model_post_is_kept_when_it_went_out(tmp_path):
    run_file(tmp_path / "out", "old-id", TODAY, "changes-daily", POST)     # a job id from before `up`
    sent = []
    cc.keep([job("changes-daily")], TODAY, {"LOGOS_CHANGES_URL": "http://r/changes", "LOGOS_CHANGES_TOKEN": "t"},
            brain=str(tmp_path / "brain"), output=str(tmp_path / "out"), sent_path=str(tmp_path / "sent.json"),
            fetch=fetch_for(), post=lambda e, body: sent.append(body))
    text = (tmp_path / "brain" / "changelog" / "2026-11.md").read_text()
    assert "Vault search finds photos" in text and "plain fallback" not in text       # one post a day: the model's
    assert "What changed today" not in text
    assert sent[0]["days"][-1] == {"date": "2026-11-26", "text": book.clean_post(POST)}


def test_the_plain_list_is_kept_when_the_model_post_did_not_go_out(tmp_path):
    run_file(tmp_path / "out", "changes-daily-id", TODAY, "changes-daily", POST)   # ran, but not delivered
    cc.keep([job("changes-daily", err="matrix down")], TODAY, {}, brain=str(tmp_path / "brain"),
            output=str(tmp_path / "out"), sent_path=str(tmp_path / "sent.json"), fetch=fetch_for())
    text = (tmp_path / "brain" / "changelog" / "2026-11.md").read_text()
    assert "- Plain fallback line" in text and "Vault search" not in text and text.count("## Thursday") == 1


def test_the_weekly_roll_up_is_never_kept(tmp_path):
    run_file(tmp_path / "out", "w", SUNDAY, "changes-week", "**What changed this week**\n\nLogos\n- the week")
    run_file(tmp_path / "out", "d", SUNDAY, "changes-daily", POST)
    jobs = [job("changes-daily", when="2026-11-22T16:01:00+00:00"), job("changes-week", when="2026-11-22T16:11:00+00:00")]
    cc.keep(jobs, SUNDAY, {}, brain=str(tmp_path / "brain"), output=str(tmp_path / "out"),
            sent_path=str(tmp_path / "sent.json"), fetch=fetch_for())
    text = (tmp_path / "brain" / "changelog" / "2026-11.md").read_text()
    assert "the week" not in text and "Vault search" in text


def test_a_missed_day_is_filled_in_and_docmost_is_told_only_once(tmp_path):
    yesterday = TODAY - datetime.timedelta(days=1)
    run_file(tmp_path / "out", "d", yesterday, "changes-daily", POST)
    sent, seen = [], []
    args = dict(brain=str(tmp_path / "brain"), output=str(tmp_path / "out"), sent_path=str(tmp_path / "sent.json"),
                fetch=fetch_for(seen), post=lambda e, body: sent.append(body))
    e = {"LOGOS_CHANGES_URL": "http://r/changes", "LOGOS_CHANGES_TOKEN": "t"}
    cc.keep([job("changes-daily", "error")], TODAY, e, **args)
    kept = book.parse((tmp_path / "brain" / "changelog" / "2026-11.md").read_text())
    assert set(kept) == {TODAY, yesterday} and "Vault search" in kept[yesterday]       # from its model run
    assert [d["date"] for d in sent[0]["days"]] == ["2026-11-25", "2026-11-26"]
    cc.keep([job("changes-daily", "error")], TODAY, e, **args)
    assert len(sent) == 1                                                             # nothing new for the reader


def test_a_reader_that_is_down_never_stops_the_plain_list(tmp_path, monkeypatch, capsys):
    def boom(e, body):
        raise OSError("down")
    cc.keep([job("changes-daily", "error")], TODAY, {"LOGOS_CHANGES_URL": "http://r/changes"},
            brain=str(tmp_path / "brain"), output=str(tmp_path / "out"), sent_path=str(tmp_path / "sent.json"),
            fetch=fetch_for(), post=boom)
    assert (tmp_path / "brain" / "changelog" / "2026-11.md").exists() and not (tmp_path / "sent.json").exists()
    out = capsys.readouterr()
    assert out.out == ""                                                  # nothing extra goes to the chat
    assert "changelog: Docmost did not take" in out.err and "OSError: down" in out.err   # but the log says why


def test_days_kept_while_the_reader_refused_are_sent_at_the_next_run(tmp_path):
    # The brain kept the last days, but the reader never took them (no changelog-sent.json):
    # the next run hands every kept day of the last week to Docmost in one go.
    e = {"LOGOS_CHANGES_URL": "http://r/changes", "LOGOS_CHANGES_TOKEN": "t"}
    args = dict(brain=str(tmp_path / "brain"), output=str(tmp_path / "out"), sent_path=str(tmp_path / "sent.json"),
                fetch=fetch_for())
    days = {TODAY - datetime.timedelta(days=i): f"- kept line {i}" for i in range(1, 4)}
    book.write_brain(str(tmp_path / "brain"), days)
    sent = []
    cc.keep([job("changes-daily", "error")], TODAY, e, post=lambda e, body: sent.append(body), **args)
    dates = [d["date"] for d in sent[0]["days"]]
    assert set(dates) >= {d.isoformat() for d in days} | {TODAY.isoformat()}
    assert (tmp_path / "sent.json").exists()


# ── the reader ───────────────────────────────────────────────────────────

def test_the_reader_takes_the_changelog_only_with_a_changes_token():
    svc = ws.Service("http://x", {"gary": {"token": "tg"}}, ws.Filter([], []), log=lambda m: None)
    svc.changes_agents = {"household": {"token": "th"}}
    server = ws.ThreadingHTTPServer(("127.0.0.1", 0), ws.make_weather_handler(svc))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"

    def post(body, token=None, path="/changelog"):
        req = urllib.request.Request(base + path, data=json.dumps(body).encode(), method="POST",
                                     headers={"Authorization": f"Bearer {token}"} if token else {})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    day = {"days": [{"date": "2026-11-26", "text": POST}]}
    try:
        assert post(day, "th")[0] == 503                                          # no Docmost: off
        dm = FakeDocmost()
        svc.changelog = book.DocmostBook(dm, beside="backlog", log=lambda m: None)
        assert post(day)[0] == 401 and post(day, "tg")[0] == 401                  # a web token does not open it
        assert post(day, "th", "/other")[0] == 404
        assert post({"days": [{"date": "soon", "text": "x"}]}, "th")[0] == 400
        status, out = post(day, "th")
        assert status == 200 and out["saved"] == ["2026-11-26"]
        assert "Vault search" in dm.pages[svc.changelog.page]["content"]
    finally:
        server.shutdown()


def test_the_changelog_pages_become_readable_docs():
    svc = ws.Service("http://x", {}, ws.Filter([], []), log=lambda m: None)
    svc.docs = ws.Docs(FakeDocmost(), ["homelab-root"], log=lambda m: None)
    svc.changelog = book.DocmostBook(FakeDocmost(), page="cl1", log=lambda m: None)
    svc.read_changelog_too()
    assert svc.docs.roots == ["homelab-root", "cl1"]


def test_reader_config_names_the_changelog_page_and_never_the_login():
    agents = {"household": {"role": "household", "changes": {"enabled": True}}}
    dm = {"DOCMOST_URL": "https://docs.example", "DOCMOST_REQUESTS_PAGE": "p1", "DOCMOST_BACKLOG_PAGE": "p2",
          "DOCMOST_EMAIL": "a@example.org", "DOCMOST_PASSWORD": "secret"}
    cfg = wh.reader_config(agents, {}, [], [], None, {"household": "th"}, dm)
    assert cfg["changelog"] == {"url": "https://docs.example", "page": "", "beside": "p2"}
    assert "secret" not in json.dumps(cfg)
    assert wh.reader_config(agents, {}, [], [], None, {"household": "th"},
                            {**dm, "DOCMOST_CHANGELOG_PAGE": "p3"})["changelog"]["page"] == "p3"
    assert "changelog" not in wh.reader_config(agents, {}, [], [], None, {}, dm)    # no household agent: off


def test_the_sandbox_side_never_touches_docmost():
    for name in ("changes_check.py", "changelog_book.py", "changes_facts.py"):
        src = (JOBS / name).read_text()
        assert "DOCMOST_EMAIL" not in src and "PASSWORD" not in src and "/api/auth" not in src
    for f in ("policy.yaml", "boundary.yaml"):
        text = (JOBS.parent / "agent-image" / f).read_text()
        assert "- allow: {method: POST, path: /changelog}" in text


# ── the backfill ─────────────────────────────────────────────────────────

def _backfill():
    spec = importlib.util.spec_from_file_location("logos_changelog_backfill",
                                                  Path(ws.__file__).with_name("changelog_backfill.py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


bf = _backfill()


def commit(sha, title, date, parents, author="dev"):
    return {"sha": sha, "commit": {"message": title + "\n\nbody", "committer": {"date": date}, "author": {"name": author}},
            "author": {"login": author}, "parents": [{"sha": p} for p in parents]}


LOGOS_COMMITS = [                         # newest first, as GitHub lists them
    commit("c5", "Merge pull request #7 from dev/vault", "2026-11-25T12:00:00Z", ["c4", "b2"]),
    commit("b2", "wip on the branch", "2026-11-25T11:00:00Z", ["b1"]),        # the PR's own commit: left out
    commit("c4", "Lists board (#6)", "2026-11-24T10:00:00Z", ["c3"]),
    commit("c3", "Merge branch 'main' into v2", "2026-11-23T10:00:00Z", ["c2", "m1"]),
    commit("c2", "fix: chat button", "2026-09-01T10:00:00Z", ["c1"]),
    commit("c1", "First commit", "2026-08-01T10:00:00Z", []),
    commit("b1", "older branch work", "2026-11-20T11:00:00Z", ["c4"]),
]
LOGOS_PULLS = [{"number": 7, "title": "feat: vault search", "merged_at": "2026-11-25T12:00:00Z", "user": {"login": "dev"}},
               {"number": 6, "title": "Lists board", "merged_at": "2026-11-24T10:00:00Z", "user": {"login": "dev"}},
               {"number": 5, "title": "closed, never merged", "merged_at": None}]
HOMELAB_COMMITS = [commit("h3", "Update immich to 2.3.1", "2026-11-25T08:00:00Z", ["h2"], "renovate[bot]"),
                   commit("h2", "chore(deps): update jellyfin docker tag to v10.10.4", "2026-11-25T07:00:00Z", ["h1"], "renovate[bot]"),
                   commit("h1", "stack-update: rollback", "2026-09-01T07:00:00Z", [])]


class FakeGitHub(bf.GitHub):
    def __init__(self):
        super().__init__("tok", None, opener=self.answer, sleep=lambda s: None, say=lambda m: None)
        self.urls = []

    def answer(self, url, token):
        self.urls.append(url)
        if "/compare/" in url:
            return json.dumps({"ahead_by": 1, "commits": [{"sha": "c5"}]}).encode()
        if "page=" in url and not url.endswith("page=1"):
            return b"[]"
        repo = "logos" if "Logos" in url else "homelab"
        if "/commits" in url:
            return json.dumps(LOGOS_COMMITS if repo == "logos" else HOMELAB_COMMITS).encode()
        return json.dumps(LOGOS_PULLS if repo == "logos" else []).encode()


def test_history_follows_the_branch_line_and_lists_a_merged_pr_once():
    out = bf.changes_of(LOGOS_COMMITS, LOGOS_PULLS, missing={"c5"})
    assert [p["title"] for p in out["prs"]] == ["feat: vault search", "Lists board"]
    assert [p["live"] for p in out["prs"]] == [False, True]
    assert [c["title"] for c in out["commits"]] == ["fix: chat button", "First commit"]     # merges and branch work out


def test_the_rate_limit_is_waited_out_and_pages_are_kept_for_a_rerun(tmp_path):
    waits, tries = [], []

    def opener(url, token):
        tries.append(url)
        if len(tries) == 1:
            raise urllib.error.HTTPError(url, 403, "limit", {"Retry-After": "30"}, None)
        return b"[1]"
    gh = bf.GitHub("tok", tmp_path, opener=opener, sleep=waits.append, say=lambda m: None)
    assert gh.get("https://api.github.com/x") == [1] and 31.0 in waits
    again = bf.GitHub("tok", tmp_path, opener=lambda u, t: pytest.fail("asked again"), say=lambda m: None)
    assert again.get("https://api.github.com/x") == [1]


class FakeRuntime:
    def __init__(self, repo):
        self.repo, self.env, self.files, self.ran = repo, {"HOME": str(repo)}, {}, []

    def defined(self):
        return ["gary", "household"]

    def load(self, name):
        return {"role": "household", "changes": {"enabled": True}, "timezone": "UTC"} if name == "household" else {}

    def get(self, vol, rel):
        return self.files.get((vol, rel), "")

    def put(self, vol, rel, content, mode="0640"):
        self.files[(vol, rel)] = content

    def run(self, cmd, check=True):
        self.ran.append(cmd)
        return ""


def test_backfill_writes_every_day_newest_first_to_the_brain_and_docmost(tmp_path):
    rt, dm = FakeRuntime(tmp_path), FakeDocmost()
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "HEAD").write_text("c4" * 20 + "\n")              # this machine runs c4, not c5
    pages = book.DocmostBook(dm, beside="backlog", keep_days=30, log=lambda m: None)
    real = "Logos\n- the real post"
    rt.files[("logos-brain-household", "changelog/2026-11.md")] = book.render({D(2026, 11, 24): real})
    assert bf.main(["backfill"], rt=rt, gh=FakeGitHub(), pages=pages, today=TODAY, say=lambda m: None) == 0
    nov = book.parse(rt.files[("logos-brain-household", "changelog/2026-11.md")])
    assert nov[D(2026, 11, 24)] == real                                     # a real daily post is left alone
    assert nov[D(2026, 11, 25)] == ("Logos\n- Vault search (not live yet)\n\n"
                                    "Homelab\n- App updates: Immich 2.3.1, Jellyfin 10.10.4")
    sep = book.parse(rt.files[("logos-brain-household", "changelog/2026-09.md")])
    assert sep[D(2026, 9, 1)] == "Logos\n- Chat button\n\nHomelab\n- Stack-update: rollback"
    assert ("logos-brain-household", "changelog/2026-08.md") in rt.files
    assert ("logos-brain-household", book.POINTER) in rt.files
    main = dm.pages[pages.page]["content"]
    assert "25 November 2026" in main and "24 November" not in main and "Changelog 2026-09" in main
    assert sorted(p["title"] for p in dm.pages.values() if p["title"].startswith("Changelog 20")) == \
        ["Changelog 2026-08", "Changelog 2026-09"]
    dm.calls.clear()
    bf.main(["backfill"], rt=rt, gh=FakeGitHub(), pages=pages, today=TODAY, say=lambda m: None)
    assert dm.writes() == []                                                # a re-run changes nothing


def test_backfill_days_and_dry_run(tmp_path):
    rt, gh, said = FakeRuntime(tmp_path), FakeGitHub(), []
    assert bf.main(["backfill", "--days", "3", "--dry-run"], rt=rt, gh=gh, pages=object(), today=TODAY, say=said.append) == 0
    out = "\n".join(said)
    assert "## Wednesday 25 November 2026" in out and "September" not in out and rt.files == {}
    assert any("since=2026-11-24" in u for u in gh.urls)


def test_a_named_merge_is_one_line_and_gits_own_merge_wording_is_not():
    from gateway import changelog_backfill as cb
    def c(sha, title, parents):
        return {"sha": sha, "parents": [{"sha": p} for p in parents],
                "commit": {"message": title, "committer": {"date": "2026-11-30T19:00:00Z"}, "author": {"name": "x"}}}
    got = cb.changes_of([c("a", "Merge W2: read a web page (read_page)\n\nbody", ["d", "q"]),
                         c("d", "Fix a thing", ["b"]),
                         c("b", "Merge branch 'main' into v2", ["z", "q"])], [])
    assert [x["title"] for x in got["commits"]] == ["W2: read a web page (read_page)", "Fix a thing"]
