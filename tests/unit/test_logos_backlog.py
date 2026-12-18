"""scripts/logos-backlog: one change at a time to the Docmost backlog page, compare-and-swap."""
import importlib.machinery, importlib.util, pathlib

import pytest

_path = str(pathlib.Path(__file__).resolve().parents[2] / "scripts" / "logos-backlog")
_loader = importlib.machinery.SourceFileLoader("logos_backlog", _path)
bl = importlib.util.module_from_spec(importlib.util.spec_from_loader("logos_backlog", _loader))
_loader.exec_module(bl)

TODAY = bl.today()


@pytest.fixture(autouse=True)
def _one_day(monkeypatch):
    """TODAY is read once when the file is imported; the script reads the date at each call. A run across midnight saw two
    different days, so the day is pinned to TODAY for every test."""
    monkeypatch.setattr(bl, "today", lambda: TODAY)

# The shape Docmost's markdown export gives: an empty header row, then the real header as a body row,
# cells padded to the column width.
PAGE = """*Last updated: 2026-11-29 seeded from the spec*

## Open work

|      |                    |             |              |      |
| ---- | ------------------ | ----------- | ------------ | ---- |
| Area | Item               | Status      | What is left | Size |
| Logos | Energy budget     | Later       | All of it    | L    |
| Logos | Vault search FR    | Not started | Model choice | M    |
| Voice | Speaker announce  | Live        | Admin to hear| S    |
| Voice | Speaker \\| wake   | Testing     | Field test   | S    |

## Waiting on the admin

- [ ] Pick the French embedding model
- [ ] Say yes to the second calendar drafts

## Parked or dropped

|      |              |         |                 |
| ---- | ------------ | ------- | --------------- |
| Area | Item         | Status  | Why             |
| Logos | Model review | Dropped | keeping the model|

## Done recently

|      |            |                  |                |
| ---- | ---------- | ---------------- | -------------- |
| Date | Area       | Item             | Note           |
| 2026-11-30 | Logos | Birthdays   | deployed       |
"""


class FakeDocmost:
    """Docmost's two page calls; `between` runs after a given read, standing in for another session."""

    def __init__(self, content=PAGE):
        self.content, self.reads, self.writes, self.between = content, 0, [], {}

    def call(self, path, body):
        assert body["pageId"] == "page-1"
        if path == "/api/pages/info":
            assert body["format"] == "markdown"
            self.reads += 1
            out = {"data": {"content": self.content, "title": "Logos backlog"}}
            if self.reads in self.between:
                self.between[self.reads](self)
            return out
        if path == "/api/pages/update":
            assert body["operation"] == "replace" and body["format"] == "markdown"
            self.writes.append(body["content"])
            self.content = body["content"]
            return {"data": {}}
        raise AssertionError(path)


def run(dm, tmp_path, *argv):
    return bl.main(list(argv), dm=dm, page="page-1", backups=tmp_path / "backups")


def open_rows(text):
    lines = text.split("\n")
    t = bl.open_table(lines)
    return [t.values(r) for r in t.rows]


def test_reads_docmost_tables_with_the_empty_header_row():
    t = bl.open_table(PAGE.split("\n"))
    assert t.roles == ["area", "item", "status", "left", "size"]
    assert [v["item"] for v in open_rows(PAGE)][:2] == ["Energy budget", "Vault search FR"]
    assert len(t.rows) == 4


def test_add_goes_after_the_last_row_of_its_area_and_keeps_other_rows_byte_for_byte(tmp_path):
    dm = FakeDocmost()
    assert run(dm, tmp_path, "add", "--area", "logos", "--item", "Shared skills", "--status", "New",
               "--left", "Design", "--size", "M") == 0
    new = dm.content.split("\n")
    i = new.index("| Logos | Shared skills | New | Design | M |")
    assert new[i - 1].startswith("| Logos | Vault search FR")
    old = PAGE.split("\n")
    assert [l for l in new if l != new[i]] == old          # nothing else moved or changed


def test_add_of_a_new_area_goes_at_the_end_of_the_table(tmp_path):
    dm = FakeDocmost()
    run(dm, tmp_path, "add", "--area", "Homelab", "--item", "Backups", "--status", "New")
    rows = open_rows(dm.content)
    assert rows[-1] == {"area": "Homelab", "item": "Backups", "status": "New", "left": "", "size": ""}


def test_add_refuses_a_duplicate(tmp_path, capsys):
    dm = FakeDocmost()
    assert run(dm, tmp_path, "add", "--area", "Logos", "--item", "energy budget", "--status", "x") == 2
    assert dm.writes == [] and "already" in capsys.readouterr().err


def test_status_changes_one_cell_only(tmp_path):
    dm = FakeDocmost()
    assert run(dm, tmp_path, "status", "vault search", "In progress") == 0
    changed = [(a, b) for a, b in zip(PAGE.split("\n"), dm.content.split("\n")) if a != b]
    assert changed == [("| Logos | Vault search FR    | Not started | Model choice | M    |",
                        "| Logos | Vault search FR    | In progress | Model choice | M    |")]


def test_an_escaped_pipe_stays_inside_its_cell(tmp_path):
    dm = FakeDocmost()
    assert run(dm, tmp_path, "status", "speaker | wake", "Live") == 0
    assert "| Voice | Speaker \\| wake   | Live        | Field test   | S    |" in dm.content


def test_zero_or_two_matches_fail_loudly_and_write_nothing(tmp_path, capsys):
    dm = FakeDocmost()
    assert run(dm, tmp_path, "status", "nothing like it", "x") == 2
    assert "no row" in capsys.readouterr().err
    assert run(dm, tmp_path, "done", "speaker") == 2
    err = capsys.readouterr().err
    assert "2 rows" in err and "Speaker announce" in err
    assert dm.writes == []


def test_an_exact_item_wins_over_partial_matches(tmp_path):
    page = PAGE.replace("| Voice | Speaker announce  |", "| Voice | Speaker           |")
    dm = FakeDocmost(page)
    assert run(dm, tmp_path, "status", "Speaker", "Done-ish") == 0
    assert "| Voice | Speaker           | Done-ish    |" in dm.content


def test_done_moves_the_row_to_the_top_of_done_recently_dated(tmp_path):
    dm = FakeDocmost()
    assert run(dm, tmp_path, "done", "energy", "--note", "shipped abc1234") == 0
    assert "Energy budget" not in bl.section_text(dm.content, bl.OPEN, "Open work")
    done = bl.section_text(dm.content, bl.DONE, "Done").split("\n")
    first_row = done.index("| Date | Area       | Item             | Note           |") + 1
    assert done[first_row] == f"| {TODAY} | Logos | Energy budget | shipped abc1234 |"
    assert done[first_row + 1].startswith("| 2026-11-30 | Logos | Birthdays")


def test_park_and_drop_move_the_row_with_the_reason(tmp_path):
    dm = FakeDocmost()
    assert run(dm, tmp_path, "park", "vault search", "--why", "after households") == 0
    assert run(dm, tmp_path, "drop", "speaker announce", "--why", "not needed") == 0
    parked = bl.section_text(dm.content, bl.PARKED, "Parked")
    assert "| Voice | Speaker announce | Dropped | not needed |" in parked
    assert "| Logos | Vault search FR | Parked | after households |" in parked
    assert len(open_rows(dm.content)) == 2


def test_park_without_a_why_column_puts_the_reason_in_status(tmp_path):
    page = PAGE.replace("| Area | Item         | Status  | Why             |", "| Area | Item         | Status  |")
    dm = FakeDocmost(page)
    run(dm, tmp_path, "park", "energy", "--why", "later")
    assert "| Logos | Energy budget | Parked: later |" in dm.content


def test_waiting_add_and_tick(tmp_path, capsys):
    dm = FakeDocmost()
    assert run(dm, tmp_path, "wait-add", "Answer the W2 questions") == 0
    wait = bl.section_text(dm.content, bl.WAITING, "Waiting").split("\n")
    assert wait[-1] == "- [ ] Answer the W2 questions"
    assert run(dm, tmp_path, "wait-done", "french") == 0
    assert "- [x] Pick the French embedding model" in dm.content
    assert run(dm, tmp_path, "wait-done", "french") == 2          # already ticked: nothing open matches
    assert run(dm, tmp_path, "wait-done", "W2", "--remove") == 0
    assert "W2" not in dm.content


def test_touch_rewrites_the_last_updated_line_keeping_its_emphasis(tmp_path):
    dm = FakeDocmost()
    assert run(dm, tmp_path, "touch", "sorted requests") == 0
    assert dm.content.split("\n")[0] == f"*Last updated: {TODAY}: sorted requests*"


def test_show_prints_one_section(tmp_path, capsys):
    dm = FakeDocmost()
    assert run(dm, tmp_path, "show", "--waiting") == 0
    out = capsys.readouterr().out
    assert out.startswith("## Waiting on the admin") and "Open work" not in out and dm.writes == []


def test_dry_run_writes_nothing(tmp_path, capsys):
    dm = FakeDocmost()
    assert run(dm, tmp_path, "done", "energy", "--dry-run") == 0
    assert dm.writes == [] and "+| " in capsys.readouterr().out


def test_a_concurrent_edit_between_read_and_write_is_kept(tmp_path, capsys):
    """Another session adds a row after our first read; our status change lands on top of theirs."""
    dm = FakeDocmost()

    def other_session(d):
        d.content = d.content.replace("| Voice | Speaker announce",
                                      "| Logos | Other session's row | New | x | S |\n| Voice | Speaker announce")
    dm.between[1] = other_session
    assert run(dm, tmp_path, "status", "energy", "Started") == 0
    assert len(dm.writes) == 1
    assert "Other session's row" in dm.content
    assert "| Logos | Energy budget     | Started     |" in dm.content
    assert "trying again" in capsys.readouterr().out
    # the backup is the page as it was just before our write: with their row, without our change
    saved = list((tmp_path / "backups").glob("backlog-*.md"))
    assert len(saved) == 1 and "Other session's row" in saved[0].read_text() and "Started" not in saved[0].read_text()


def test_a_concurrent_edit_that_removes_our_item_fails_loudly(tmp_path, capsys):
    dm = FakeDocmost()
    dm.between[1] = lambda d: setattr(d, "content", d.content.replace(
        "| Logos | Energy budget     | Later       | All of it    | L    |\n", ""))
    assert run(dm, tmp_path, "done", "energy") == 2
    assert dm.writes == [] and "no row" in capsys.readouterr().err


def test_a_page_that_keeps_changing_is_left_alone(tmp_path, capsys):
    dm = FakeDocmost()
    for n in range(1, 10):
        dm.between[n] = lambda d, n=n: setattr(d, "content", d.content + f"\nnote {n}")
    assert run(dm, tmp_path, "status", "energy", "x") == 2
    assert dm.writes == [] and "kept changing" in capsys.readouterr().err


def test_a_write_lost_to_a_simultaneous_writer_is_warned_about(tmp_path, capsys):
    dm = FakeDocmost()
    real = dm.call

    def call(path, body):
        out = real(path, body)
        if path == "/api/pages/update":                  # someone replaces the page right after us
            dm.content = PAGE
        return out
    dm.call = call
    assert run(dm, tmp_path, "status", "energy", "Started") == 0
    assert "WARNING" in capsys.readouterr().out


def test_backups_keep_the_last_fifty(tmp_path):
    for n in range(55):
        bl.backup(tmp_path, f"page {n}")
    saved = sorted(tmp_path.glob("backlog-*.md"))
    assert len(saved) == 50 and saved[-1].read_text() == "page 54"


def test_missing_section_writes_nothing(tmp_path, capsys):
    dm = FakeDocmost(PAGE.replace("## Parked or dropped", "## Elsewhere"))
    assert run(dm, tmp_path, "park", "energy", "--why", "x") == 2
    assert dm.writes == [] and "Parked or dropped" in capsys.readouterr().err


def test_plain_markdown_tables_work_too(tmp_path):
    page = "## Open work\n\n| Area | Item | Status |\n| --- | --- | --- |\n| Logos | A thing | New |\n\n## Done recently\n\n- 2026-11-01 · old\n"
    dm = FakeDocmost(page)
    assert run(dm, tmp_path, "add", "--area", "Logos", "--item", "B thing", "--status", "New") == 0
    assert run(dm, tmp_path, "done", "a thing", "--note", "ok") == 0
    assert "| Logos | B thing | New |" in dm.content
    assert f"- {TODAY} · Logos · A thing · ok\n- 2026-11-01 · old" in dm.content


# The exact shape the real page's export gave: empty header, separator, SEVERAL empty rows, then the
# real header. (Contents are placeholders.)
REAL_SHAPE = """## Open work

|     |     |     |     |     |
| --- | --- | --- | --- | --- |
|     |     |     |     |     |
|     |     |     |     |     |
|     |     |     |     |     |
|     |     |     |     |     |
| Area | Item | Status | What is left | Size |
| Calendar | F52 Energy budget | Not started | Rules per person, … | L   |
| Calendar | C9 Week view | In progress | Tests | M   |
| Voice | V4 Room speakers | Not started | All of it | L   |

## Waiting on the admin

- [ ] Something to decide

## Done recently

|     |     |     |     |
| --- | --- | --- | --- |
|     |     |     |     |
| Date | Area | Item | Note |
| 2026-11-30 | Logos | Old thing | ok |
"""


@pytest.mark.parametrize("page", [REAL_SHAPE, REAL_SHAPE.replace("|     |     |     |     |     |\n", "", 5)
                                  .replace("| --- | --- | --- | --- | --- |\n", "|     |     |     |     |     |\n"
                                           "| --- | --- | --- | --- | --- |\n")],
                         ids=["several-empty-rows", "no-empty-rows"])
def test_docmost_tables_with_empty_rows_before_the_header(tmp_path, page):
    t = bl.open_table(page.split("\n"))
    assert t.roles == ["area", "item", "status", "left", "size"]
    assert [t.cell(r, "item") for r in t.rows] == ["F52 Energy budget", "C9 Week view", "V4 Room speakers"]
    dm = FakeDocmost(page)
    assert run(dm, tmp_path, "status", "energy budget", "Started") == 0
    assert run(dm, tmp_path, "add", "--area", "calendar", "--item", "C10 Agenda", "--status", "New") == 0
    assert run(dm, tmp_path, "done", "week view", "--note", "shipped") == 0
    new = dm.content.split("\n")
    assert "| Calendar | F52 Energy budget | Started     | Rules per person, … | L   |" in new
    assert new.index("| Calendar | C10 Agenda | New |  |  |") == new.index("| Calendar | F52 Energy budget | Started     | Rules per person, … | L   |") + 1
    assert f"| Date | Area | Item | Note |\n| {TODAY} | Calendar | C9 Week view | shipped |\n| 2026-11-30" in dm.content
    # every other line, the empty rows included, is as it was
    old = page.split("\n")
    kept = [l for l in old if "Energy budget" not in l and "Week view" not in l]
    assert [l for l in new if l in kept] == kept


def test_batch_applies_every_line_in_one_write(tmp_path, monkeypatch, capsys):
    import io
    dm = FakeDocmost(REAL_SHAPE)
    monkeypatch.setattr("sys.stdin", io.StringIO(
        '# triage\nstatus "energy budget" "In progress"\n\ndone "week view" --note "deployed abc"\n'
        'wait-add "Pick a colour"\ntouch "sorted 2 requests"\n'))
    assert run(dm, tmp_path, "batch") == 0
    assert len(dm.writes) == 1 and dm.reads == 3          # read, check, read back
    assert "In progress" in dm.content and "| C9 Week view | deployed abc |" in dm.content
    assert "- [ ] Pick a colour" in dm.content and f"Last updated: {TODAY}: sorted 2 requests" in dm.content
    out = capsys.readouterr().out
    assert "status" in out and "moved to Done recently" in out


def test_batch_is_all_or_nothing(tmp_path, monkeypatch, capsys):
    import io
    dm = FakeDocmost(REAL_SHAPE)
    monkeypatch.setattr("sys.stdin", io.StringIO('status "energy" "x"\ndone "calendar nothing"\n'))
    assert run(dm, tmp_path, "batch") == 2
    assert dm.writes == [] and "line 2" in capsys.readouterr().err
    for bad in ('show\n', 'status "energy" "x" --dry-run\n', 'frobnicate x\n', '\n# only a comment\n'):
        monkeypatch.setattr("sys.stdin", io.StringIO(bad))
        assert run(dm, tmp_path, "batch") == 2
    assert dm.writes == []


def test_batch_redoes_every_line_when_the_page_moved(tmp_path, monkeypatch):
    import io
    dm = FakeDocmost(REAL_SHAPE)
    dm.between[1] = lambda d: setattr(d, "content", d.content.replace(
        "| Voice | V4 Room speakers", "| Voice | Theirs | New | x | S |\n| Voice | V4 Room speakers"))
    monkeypatch.setattr("sys.stdin", io.StringIO('status "energy" "A"\nstatus "room speakers" "B"\n'))
    assert run(dm, tmp_path, "batch") == 0
    assert len(dm.writes) == 1 and "| Voice | Theirs |" in dm.content
    assert "| Started" not in dm.content and "| A " in dm.content and "| B " in dm.content


class StandIn:
    """A local Docmost: login sets a cookie; page info/update need it; `fail` answers the next calls
    to a path with an HTTP status (and headers) instead."""

    def __init__(self):
        import json, threading
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        self.content, self.calls, self.fail, self.tokens = PAGE, [], {}, 0
        me = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def answer(self, code, out=None, headers=()):
                data = json.dumps(out or {}).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                for k, v in headers:
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(data)

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                me.calls.append(self.path)
                if me.fail.get(self.path):
                    code, headers = me.fail[self.path].pop(0)
                    return self.answer(code, headers=headers)
                if self.path == "/api/auth/login":
                    assert body == {"email": "a@example.org", "password": "pw"}
                    me.tokens += 1
                    return self.answer(200, headers=[("Set-Cookie", f"authToken=t{me.tokens}; Path=/; HttpOnly")])
                if f"authToken=t{me.tokens}" not in (self.headers.get("Cookie") or ""):
                    return self.answer(401)
                if self.path == "/api/pages/info":
                    return self.answer(200, {"data": {"content": me.content}})
                if self.path == "/api/pages/update":
                    me.content = body["content"]
                    return self.answer(200)
                self.answer(404)

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()

    def logins(self):
        return self.calls.count("/api/auth/login")


@pytest.fixture
def standin(tmp_path, monkeypatch):
    s = StandIn()
    (tmp_path / "cfg" / "logos").mkdir(parents=True)
    (tmp_path / "cfg" / "logos" / "docmost").write_text(
        f"DOCMOST_URL=http://127.0.0.1:{s.srv.server_address[1]}\nDOCMOST_EMAIL=a@example.org\n"
        "DOCMOST_PASSWORD=pw\nDOCMOST_BACKLOG_PAGE=page-1\n")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setattr(bl.Path, "home", classmethod(lambda cls: tmp_path))
    yield s
    s.srv.shutdown()


def test_end_to_end_through_the_real_client_and_config(tmp_path, standin):
    assert bl.main(["status", "energy", "Started"]) == 0
    assert "| Logos | Energy budget     | Started     |" in standin.content
    assert standin.calls[0] == "/api/auth/login" and standin.calls.count("/api/pages/update") == 1
    assert len(list((tmp_path / ".logos" / "backlog-backups").glob("backlog-*.md"))) == 1


def test_runs_in_a_row_reuse_one_login(tmp_path, standin):
    for status in ("A", "B", "C"):
        assert bl.main(["status", "energy", status]) == 0
    assert standin.logins() == 1
    (cached,) = (tmp_path / "cache" / "logos").glob("docmost-session-*")
    assert cached.stat().st_mode & 0o777 == 0o600
    assert "authToken" in cached.read_text()


def test_an_old_or_refused_session_means_a_new_login(tmp_path, standin):
    import os, time
    assert bl.main(["show"]) == 0
    (cached,) = (tmp_path / "cache" / "logos").glob("docmost-session-*")
    old = time.time() - bl.SESSION_TTL - 10
    os.utime(cached, (old, old))
    assert bl.main(["show"]) == 0
    assert standin.logins() == 2                     # too old: not used
    standin.tokens += 1                              # the server forgets the session
    assert bl.main(["status", "energy", "X"]) == 0
    assert standin.logins() == 3 and "| X " in standin.content
    cached.chmod(0o644)                              # readable by others: never trusted
    assert bl.main(["show"]) == 0 and standin.logins() == 4


def test_too_many_requests_is_waited_out(tmp_path, standin, monkeypatch, capsys):
    waits = []
    monkeypatch.setattr(bl, "SLEEP", waits.append)
    standin.fail["/api/auth/login"] = [(429, [("Retry-After", "7")])]
    standin.fail["/api/pages/info"] = [(429, []), (429, [])]
    assert bl.main(["status", "energy", "Later on"]) == 0
    assert waits == [7.0, 2.0, 4.0]
    assert "| Later on " in standin.content and "too many requests" in capsys.readouterr().err


def test_too_many_requests_for_too_long_gives_up(tmp_path, standin, monkeypatch, capsys):
    monkeypatch.setattr(bl, "SLEEP", lambda s: None)
    standin.fail["/api/pages/info"] = [(429, [])] * 10
    assert bl.main(["status", "energy", "x"]) == 1
    assert "429" in capsys.readouterr().err and standin.calls.count("/api/pages/update") == 0
