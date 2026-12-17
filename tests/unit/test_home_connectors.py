"""Home connectors on the homelab gate: gateway/home_connectors.py, gateway/jellyseerr.py, the plugin's tools.

Nothing here reaches a home network: Jellyseerr and Docmost are stand-in HTTP servers on 127.0.0.1 that answer
in the shapes the clients expect, with made-up titles, spaces and keys.
"""
import json
import os
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
import yaml

from gateway import home_connectors as hc
from gateway import homelab_gate as hg
from gateway import jellyseerr as js
from tests.unit.test_agent_runtime import repo  # noqa: F401  (a fixture the http fixture needs)
from tests.unit.test_homelab_gate import (HOUSE, HOUSE_DEF, KEY, READ_ONLY_DEF, _house_rt, http, plugin, run,  # noqa: F401
                                          write_menu)

ADMINS = ["gary"]
GARY = {"username": "gary", "role": "admin"}
API_KEY = "made-up-key"


@pytest.fixture
def env(tmp_path):
    return {"HOME": str(tmp_path), "XDG_CONFIG_HOME": str(tmp_path / "config")}


@pytest.fixture(autouse=True)
def fresh():
    hc._CANDIDATES.clear()
    hc._BOOKS.clear()
    yield
    hc._CANDIDATES.clear()
    hc._BOOKS.clear()


def serve(handler):
    class H(BaseHTTPRequestHandler):
        def _go(self):
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n) or b"null") if n else None
            parts = urllib.parse.urlsplit(self.path)
            status, out, headers = handler(self.command, parts.path, urllib.parse.parse_qs(parts.query), body, self.headers, self.path)
            raw = json.dumps(out).encode()
            self.send_response(status)
            for k, v in headers.items():
                self.send_header(k, v)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        do_GET = do_POST = _go

        def log_message(self, *a):
            pass
    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_port}"


def write(env, name, text, mode=0o600):
    d = hg.config_dir(env)
    d.mkdir(parents=True, exist_ok=True)
    (d / name).write_text(text)
    os.chmod(d / name, mode)


def events(env):
    return [l["event"] for l in hg.load(env)["log"]]


# ── a stand-in Jellyseerr ────────────────────────────────────────────────────────────────────

SEARCH = {"page": 1, "totalResults": 4, "results": [
    {"id": 11, "mediaType": "movie", "title": "The Made-up Film", "releaseDate": "2021-03-04"},
    {"id": 12, "mediaType": "movie", "title": "The Made-up Film II", "releaseDate": "2023-01-01", "mediaInfo": {"status": 5}},
    {"id": 21, "mediaType": "tv", "name": "A Made-up Series", "firstAirDate": "2019-09-09", "mediaInfo": {"status": 4}},
    {"id": 31, "mediaType": "person", "name": "Someone Made Up"},
    {"id": 99, "mediaType": "movie", "title": "The Broken Film"},
    {"id": "x", "mediaType": "movie"}, "not an object"]}


@pytest.fixture
def jelly(env):
    seen = []

    def handler(method, path, query, body, headers, raw):
        seen.append((method, path, query, body, raw))
        if headers.get("X-Api-Key") != API_KEY:
            return 401, {"message": "bad key"}, {}
        if (method, path) == ("GET", "/api/v1/search"):
            return 200, SEARCH, {}
        if (method, path) == ("POST", "/api/v1/request"):
            if body["mediaId"] == 99:
                return 500, {"message": f"it broke, and here is your {API_KEY}"}, {}
            if body.get("seasons") == [9]:
                return 202, {"message": "No seasons available to request"}, {}
            return 201, {"id": 1, "status": 2}, {}
        if (method, path) == ("GET", "/api/v1/request"):
            return 200, {"results": [
                {"id": 2, "status": 2, "type": "movie", "createdAt": "2026-01-02T10:00:00.000Z",
                 "media": {"tmdbId": 11, "mediaType": "movie", "status": 3}, "requestedBy": {"displayName": "Gary"}},
                {"id": 1, "status": 1, "type": "tv", "createdAt": "2026-01-01T10:00:00.000Z", "seasons": [{"seasonNumber": 2}, {"seasonNumber": 1}],
                 "media": {"tmdbId": 77, "mediaType": "tv", "status": 2}, "requestedBy": {"username": "bela"}},
                {"id": 0, "media": None}]}, {}
        if (method, path) == ("GET", "/api/v1/tv/77"):
            return 200, {"name": "Another Made-up Series", "firstAirDate": "2015-05-05"}, {}
        return 404, {"message": "no"}, {}
    srv, base = serve(handler)
    write(env, js.CONFIG_FILE, f"# made up\nJELLYSEERR_URL={base}/\nJELLYSEERR_API_KEY={API_KEY}\n")
    yield seen
    srv.shutdown()


def ask(env, op, action, args=None, agent_def=HOUSE_DEF, agent="house"):
    return hc.handle(env, agent, agent_def, op, action, args, ADMINS)


def test_jellyseerr_not_set_up_is_said_plainly(env):
    for action, args in (("search", {"title": "x"}), ("request", {"id": "movie:11"}), ("requests", None)):
        out, req, _ = ask(env, "jellyseerr", action, args)
        assert out["done"] is False and out["reason"] == "not_set_up" and "not set up" in out["tell"] and req is None
    assert js.status(env) == {"set_up": False, "problem": ""}
    write(env, js.CONFIG_FILE, f"JELLYSEERR_URL=http://192.0.2.30:5055\nJELLYSEERR_API_KEY={API_KEY}\n", mode=0o644)
    assert "chmod 600" in js.status(env)["problem"]                     # a key others can read is not used
    assert ask(env, "jellyseerr", "search", {"title": "x"})[0]["reason"] == "not_set_up"
    for text, word in (("JELLYSEERR_URL=ftp://192.0.2.30\nJELLYSEERR_API_KEY=k\n", "JELLYSEERR_URL"),
                       ("JELLYSEERR_URL=http://u:p@192.0.2.30\nJELLYSEERR_API_KEY=k\n", "no login"),
                       ("JELLYSEERR_URL=http://192.0.2.30\n", "JELLYSEERR_API_KEY")):
        write(env, js.CONFIG_FILE, text)
        assert word in js.status(env)["problem"]
    write(env, js.CONFIG_FILE, f"JELLYSEERR_URL=http://192.0.2.30:5055\nJELLYSEERR_API_KEY={API_KEY}\n")
    assert js.status(env) == {"set_up": True, "problem": ""}


def test_search_gives_candidates_and_never_an_address(env, jelly):
    out, _, line = ask(env, "jellyseerr", "search", {"title": "  made-up film & more? "})
    assert out["done"] and out["results"] == [
        {"id": "movie:11", "title": "The Made-up Film", "year": "2021", "type": "film", "status": "not requested"},
        {"id": "movie:12", "title": "The Made-up Film II", "year": "2023", "type": "film", "status": "available"},
        {"id": "tv:21", "title": "A Made-up Series", "year": "2019", "type": "series", "status": "partly available"},
        {"id": "movie:99", "title": "The Broken Film", "year": "", "type": "film", "status": "not requested"}]
    method, path, query, _, raw = jelly[0]
    assert (method, path) == ("GET", "/api/v1/search") and query["query"] == ["made-up film & more?"]
    assert "made-up%20film%20%26%20more%3F" in raw                      # every reserved character is encoded
    assert line["event"] == "jelly_look" and "made-up" not in json.dumps(hg.load(env)["log"])   # the words are not kept
    assert "127.0.0.1" not in json.dumps(out) and API_KEY not in json.dumps(out)


def test_a_request_goes_straight_through_and_is_written_down(env, jelly):
    out, req, _ = ask(env, "jellyseerr", "request", {"id": "movie:11"})
    assert out["reason"] == "search_first" and not [s for s in jelly if s[0] == "POST"]      # not from a search of its own
    ask(env, "jellyseerr", "search", {"title": "made-up"})
    assert ask(env, "jellyseerr", "request", {"id": "movie:11"}, agent="other")[0]["reason"] == "search_first"
    assert ask(env, "jellyseerr", "request", {"id": "movie:5"})[0]["reason"] == "search_first"   # an id it made up
    out, req, line = ask(env, "jellyseerr", "request", {"id": "movie:11", "asked_by": "Bela", "seasons": [1]})
    assert out["done"] and req is None and "Requested The Made-up Film (2021)" in out["tell"]
    assert [s[3] for s in jelly if s[0] == "POST"] == [{"mediaType": "movie", "mediaId": 11}]   # no approval, no seasons for a film
    assert line["event"] == "jelly_requested" and line["agent"] == "house" and line["for"] == "Bela" and line["ts"]
    assert line["label"] == "Request in Jellyseerr: The Made-up Film (2021)" and line["status"] == 201
    assert not hg.pending(env)                                          # nobody is asked
    # Again, and one that is in the library already: nothing is sent.
    assert ask(env, "jellyseerr", "request", {"id": "movie:11"})[0]["reason"] == "already"
    out, _, _ = ask(env, "jellyseerr", "request", {"id": "movie:12"})
    assert out["reason"] == "already" and "already available" in out["tell"]
    assert len([s for s in jelly if s[0] == "POST"]) == 1
    # A series: every season unless some are named; nothing new is said so.
    assert ask(env, "jellyseerr", "request", {"id": "tv:21"})[0]["done"]
    assert ask(env, "jellyseerr", "request", {"id": "tv:21", "seasons": [3, 1, 3]})[0]["done"]
    out, _, line = ask(env, "jellyseerr", "request", {"id": "tv:21", "seasons": [9]})
    assert out["done"] is False and out["reason"] == "already" and line["event"] == "jelly_nothing"
    assert [s[3].get("seasons") for s in jelly if s[0] == "POST"][1:] == ["all", [1, 3], [9]]
    # What the approvers see in Notifications: the title, the agent, who it says asked.
    items = hg.notification_items(env, GARY, {"house": "Household agent"}, hg.time.time(), 0)
    mine = [i for i in items if "The Made-up Film (2021)" in i["title"]]
    assert len(mine) == 1 and "No approval is needed" in mine[0]["text"] and "Bela asked" in mine[0]["text"]


def test_requests_are_limited_a_day(env, jelly, monkeypatch):
    monkeypatch.setattr(hc, "REQUESTS_PER_DAY", 2)
    ask(env, "jellyseerr", "search", {"title": "made-up"})
    assert ask(env, "jellyseerr", "request", {"id": "tv:21", "seasons": [1]})[0]["done"]
    assert ask(env, "jellyseerr", "request", {"id": "tv:21", "seasons": [2]})[0]["done"]
    out, _, line = ask(env, "jellyseerr", "request", {"id": "tv:21", "seasons": [3]})
    assert out == {"done": False, "reason": "rate_limited", "tell": hc.JELLY_REQUEST_LIMIT.format(n=2)}
    assert line["event"] == "refused_limit" and len([s for s in jelly if s[0] == "POST"]) == 2
    # Another agent has its own count; a day later the first may again.
    ask(env, "jellyseerr", "search", {"title": "made-up"}, agent="second")
    assert ask(env, "jellyseerr", "request", {"id": "tv:21", "seasons": [4]}, agent="second")[0]["done"]
    later = hg.time.time() + 86401
    hc._CANDIDATES["house"]["tv:21"]["ts"] = later
    assert hc.handle(env, "house", HOUSE_DEF, "jellyseerr", "request", {"id": "tv:21", "seasons": [5]}, ADMINS, now=later)[0]["done"]


def test_looks_are_limited_an_hour(env, jelly, monkeypatch):
    monkeypatch.setattr(hc, "LOOKS_PER_HOUR", 2)
    assert ask(env, "jellyseerr", "search", {"title": "made-up"})[0]["done"]
    assert ask(env, "jellyseerr", "requests")[0]["done"]
    assert ask(env, "jellyseerr", "search", {"title": "made-up"})[0]["reason"] == "rate_limited"
    assert events(env)[-1] == "refused_limit"


@pytest.mark.parametrize("action,args,word", [
    ("search", {}, "title is needed"),
    ("search", {"title": ""}, "title is 1 to 100"),
    ("search", {"title": "x" * 101}, "title is 1 to 100"),
    ("search", {"title": ["x"]}, "title is text"),
    ("search", {"title": "x", "url": "http://192.0.2.9/"}, "unknown argument url"),
    ("search", "made-up film", "arguments are an object"),
    ("request", {"id": "http://192.0.2.9/api"}, "id is the id"),
    ("request", {"id": "movie:11/../../settings"}, "id is the id"),
    ("request", {"id": "person:31"}, "id is the id"),
    ("request", {"id": 11}, "id is the id"),
    ("request", {"id": "tv:21", "seasons": "1"}, "seasons is"),
    ("request", {"id": "tv:21", "seasons": []}, "seasons is"),
    ("request", {"id": "tv:21", "seasons": [1, "2"]}, "seasons is"),
    ("request", {"id": "tv:21", "seasons": [True]}, "seasons is"),
    ("request", {"id": "tv:21", "seasons": list(range(60))}, "seasons is"),
    ("request", {"id": "tv:21", "path": "/api/v1/settings/main"}, "unknown argument path"),
    ("request", {"id": "tv:21", "asked_by": "x" * 41}, "asked_by is"),
    ("requests", {"take": 5000}, "unknown argument take"),
])
def test_bad_arguments_are_refused_before_anything_is_called(env, jelly, action, args, word):
    ask(env, "jellyseerr", "search", {"title": "made-up"})
    before = len(jelly)
    out, req, line = ask(env, "jellyseerr", action, args)
    assert out["done"] is False and out["reason"] == "bad_arguments" and word in out["tell"], out
    assert req is None and line == {} and len(jelly) == before


def test_an_unknown_action_is_refused_and_logged(env, jelly):
    for action in ("settings", "", None, ["request"], "request/../user"):
        out, _, line = ask(env, "jellyseerr", action, {})
        assert out["reason"] == "unknown" and line["event"] == "refused_unknown"
    assert jelly == []


def test_a_read_only_agent_looks_but_does_not_request(env, jelly):
    assert ask(env, "jellyseerr", "search", {"title": "made-up"}, READ_ONLY_DEF)[0]["done"]
    out, _, line = ask(env, "jellyseerr", "request", {"id": "movie:11"}, READ_ONLY_DEF)
    assert out["reason"] == "read_only" and line["event"] == "refused_read_only"
    assert not [s for s in jelly if s[0] == "POST"]


def test_a_failure_is_said_and_logged_without_the_key(env, jelly):
    ask(env, "jellyseerr", "search", {"title": "made-up"})
    out, _, line = ask(env, "jellyseerr", "request", {"id": "movie:99"})
    assert out["done"] is False and out["status"] == 500 and "it broke" in out["tell"]
    assert API_KEY not in out["tell"] and "[key]" in out["tell"]
    assert line["event"] == "jelly_failed" and line["status"] == 500
    # A wrong key, and nothing listening at all.
    write(env, js.CONFIG_FILE, js.config_path(env).read_text().replace(API_KEY, "another-made-up-key"))
    out, _, _ = ask(env, "jellyseerr", "search", {"title": "made-up"})
    assert out["status"] == 401 and "refused the key" in out["tell"] and "another-made-up-key" not in out["tell"]
    write(env, js.CONFIG_FILE, "JELLYSEERR_URL=http://127.0.0.1:9\nJELLYSEERR_API_KEY=k\n")
    out, _, line = ask(env, "jellyseerr", "requests")
    assert out["status"] == 0 and "did not answer" in out["tell"] and line["status"] == 0


def test_a_redirect_is_not_followed(env):
    def handler(method, path, query, body, headers, raw):
        return 302, {}, {"Location": "http://192.0.2.99/elsewhere"}
    srv, base = serve(handler)
    write(env, js.CONFIG_FILE, f"JELLYSEERR_URL={base}\nJELLYSEERR_API_KEY={API_KEY}\n")
    out, _, _ = ask(env, "jellyseerr", "search", {"title": "made-up"})
    srv.shutdown()
    assert out["done"] is False and out["status"] == 302 and "redirect" in out["tell"]


def test_the_recent_requests_with_their_titles(env, jelly):
    ask(env, "jellyseerr", "search", {"title": "made-up"})
    out, _, _ = ask(env, "jellyseerr", "requests")
    assert out["done"] and out["requests"] == [
        {"title": "The Made-up Film (2021)", "type": "film", "status": "approved, being fetched", "requested_by": "Gary", "when": "2026-01-02"},
        {"title": "Another Made-up Series (2015)", "type": "series", "status": "waiting for approval in Jellyseerr",
         "requested_by": "bela", "when": "2026-01-01", "seasons": [1, 2]}]
    assert [s[1] for s in jelly if s[0] == "GET"][-2:] == ["/api/v1/request", "/api/v1/tv/77"]   # only the title it lacked


def test_parsing_takes_odd_answers_without_falling_over():
    for odd in (None, [], "text", {"results": None}, {"results": [None, 3, {"mediaType": "movie"}, {"mediaType": "tv", "id": -1, "name": "x"}]}):
        assert js.candidates(odd) == []
    assert js.request_row({"type": "movie", "media": {"tmdbId": "7", "status": 5}, "status": 2, "createdAt": None})["status"] == "available"
    assert js.request_row({"type": "movie", "media": {"tmdbId": 7}, "status": 42})["status"] == "not requested"
    assert js.request_row({"type": "song", "media": {"tmdbId": 7}}) is None and js.title_of(None) == ("", "")
    assert len(js.candidates({"results": [{"id": n, "mediaType": "movie", "title": f"Film {n}"} for n in range(1, 30)]})) == js.MAX_CANDIDATES


# ── a stand-in Docmost ───────────────────────────────────────────────────────────────────────

SPACES = [{"id": "s-home", "name": "Home", "slug": "home"}, {"id": "s-plans", "name": "Holiday Plans", "slug": "plans"},
          {"id": "s-private", "name": "Private", "slug": "private"}]
TREE = {("s-home", None): [{"id": "p-wifi", "title": "Wi-Fi", "hasChildren": True}, {"id": "p-bins", "title": "Bin days"}],
        ("s-home", "p-wifi"): [{"id": "p-guest", "title": "Guest network"}],
        ("s-plans", None): [{"id": "p-ferry", "title": "Ferry"}],
        ("s-private", None): [{"id": "p-diary", "title": "Diary"}]}
PAGES = {"p-wifi": ("s-home", "# Wi-Fi\n\nThe router is in the hall.\n\nPassword: made-up-password\n"),
         "p-bins": ("s-home", "Green bin on Tuesdays."), "p-guest": ("s-home", "For visitors."),
         "p-ferry": ("s-plans", "Booked for June."), "p-diary": ("s-private", "Nobody's business.")}


@pytest.fixture
def docmost(env):
    seen = []

    def handler(method, path, query, body, headers, raw):
        seen.append((path, body))
        if path == "/api/auth/login":
            return 200, {}, {"Set-Cookie": "authToken=made-up-session; Path=/"}
        if "made-up-session" not in (headers.get("Cookie") or ""):
            return 401, {}, {}
        if path == "/api/spaces":
            return 200, {"data": {"items": SPACES, "meta": {"hasNextPage": False}}}, {}
        if path == "/api/pages/sidebar-pages":
            return 200, {"data": {"items": TREE.get((body["spaceId"], body.get("pageId")), []), "meta": {}}}, {}
        if path == "/api/search":
            # A Docmost that ignored spaceId: a page of another space comes back too.
            return 200, {"data": {"items": [{"id": "p-diary", "highlight": "<b>bin</b> diary"},
                                            {"id": "p-bins", "highlight": "Green <b>bin</b> on Tuesdays, token: made-up-token"}]}}, {}
        if path == "/api/pages/info":
            space, text = PAGES[body["pageId"]]
            return 200, {"data": {"id": body["pageId"], "spaceId": space, "content": text, "updatedAt": "2026-01-03T00:00:00Z"}}, {}
        return 404, {}, {}
    srv, base = serve(handler)

    def conf(spaces="Home, plans"):
        write(env, hc.DOCMOST_FILE, f"DOCMOST_URL={base}\nDOCMOST_EMAIL=logos@example.org\nDOCMOST_PASSWORD=made-up-password\n"
                                    "DOCMOST_READ_ROOTS=r1\n" + (f"DOCMOST_SPACES={spaces}\n" if spaces else ""))
    conf()
    yield seen, conf
    srv.shutdown()


def approve(env, decision="approve", user=GARY):
    rid = hg.pending(env)[0]["id"]
    return hg.decide(env, rid, decision, user)


def test_docmost_spaces_not_set_up(env, docmost):
    seen, conf = docmost
    conf(spaces="")                                                      # a setup with read roots only: as before, no spaces
    for action, args in (("spaces", None), ("ask", {"space": "Home"}), ("pages", {"space": "Home"}), ("read", {"space": "Home", "page": "Wi-Fi"})):
        out, req, _ = ask(env, "docmost", action, args)
        assert out["reason"] == "not_set_up" and req is None
    assert seen == [] and hc.docmost_status(env) == {"set_up": False, "problem": "", "offered": []}
    assert hg.connectors_set_up(env) == []
    conf()
    assert hc.docmost_status(env) == {"set_up": True, "problem": "", "offered": ["Home", "plans"]}
    assert hg.connectors_set_up(env) == ["docmost"]


def test_spaces_are_listed_by_name_only_and_only_those_on_offer(env, docmost):
    out, _, _ = ask(env, "docmost", "spaces")
    assert out["spaces"] == [{"space": "Holiday Plans", "access": "not approved"}, {"space": "Home", "access": "not approved"}]
    assert "s-home" not in json.dumps(out) and "Private" not in json.dumps(out) and "127.0.0.1" not in json.dumps(out)


def test_a_space_is_read_only_after_an_approver_said_yes(env, docmost):
    seen, conf = docmost
    # Before: refused, and written down.
    out, _, line = ask(env, "docmost", "pages", {"space": "Home"})
    assert out["reason"] == "no_access" and line["event"] == "refused_no_access" and "docmost_space_ask" in out["tell"]
    assert ask(env, "docmost", "read", {"space": "home", "page": "p-wifi"})[0]["reason"] == "no_access"
    assert not [p for p, _ in seen if p in ("/api/pages/info", "/api/search", "/api/pages/sidebar-pages")]
    # Asking: a question for the approvers, nothing more.
    out, req, line = ask(env, "docmost", "ask", {"space": "home", "asked_by": "Bela"})
    assert out["asked"] and "Gary" in out["tell"] and "Home" in out["tell"] and line["event"] == "asked"
    assert req["kind"] == "space" and req["space"] == "s-home" and req["approvers"] == ["gary"] and "Bela asked" in req["about"]
    assert ask(env, "docmost", "ask", {"space": "Home"})[0]["reason"] == "waiting"            # one question a space
    assert ask(env, "docmost", "spaces")[0]["spaces"][1] == {"space": "Home", "access": "asked, waiting for an answer"}
    assert ask(env, "docmost", "pages", {"space": "Home"})[0]["reason"] == "no_access"       # asking is not having
    card = [i for i in hg.notification_items(env, GARY, {"house": "Household agent"}, hg.time.time(), 0) if i["type"] == "needs"]
    assert card[0]["title"] == "Household agent wants to: Read the Docmost space Home" and "Read only" in card[0]["text"]
    # Someone who is not an approver cannot say yes.
    status, _, _ = approve(env, user={"username": "bela", "role": "user"})
    assert status == 403 and hg.load(env)["grants"] == {}
    status, body, line = approve(env)
    assert status == 200 and "Home" in body["message"] and line["event"] == "granted" and line["by"] == "gary"
    assert hg.load(env)["grants"]["house"]["s-home"]["by"] == "gary"
    # After: list, search, read. That space only.
    assert ask(env, "docmost", "spaces")[0]["spaces"][1]["access"].startswith("approved")
    out, _, line = ask(env, "docmost", "pages", {"space": "Home"})
    assert out["done"] and [(p["title"], p["where"]) for p in out["pages"]] == [
        ("Bin days", "Bin days"), ("Wi-Fi", "Wi-Fi"), ("Guest network", "Wi-Fi › Guest network")]
    assert line["event"] == "docmost_read" and line["label"] == "Read the Docmost space Home"
    out, _, _ = ask(env, "docmost", "pages", {"space": "Home", "query": "bin"})
    assert [r["page"] for r in out["results"]] == ["p-bins"]             # the other space's hit is dropped
    assert "made-up-token" not in json.dumps(out)
    assert [b for p, b in seen if p == "/api/search"] == [{"query": "bin", "spaceId": "s-home"}]
    out, _, _ = ask(env, "docmost", "read", {"space": "Home", "page": "wi-fi"})
    assert out["done"] and "router is in the hall" in out["text"] and "made-up-password" not in out["text"]
    assert out["updated"] == "2026-01-03" and out["parts"] == 1
    assert ask(env, "docmost", "read", {"space": "Home", "page": "p-wifi", "part": 2})[0]["reason"] == "unknown"
    # Another space's page, by its id or its title: not in this space, so not read.
    for page in ("p-diary", "Diary", "p-ferry", "../p-diary"):
        assert ask(env, "docmost", "read", {"space": "Home", "page": page})[0]["reason"] == "unknown"
    assert ask(env, "docmost", "pages", {"space": "Holiday Plans"})[0]["reason"] == "no_access"
    assert not [b for p, b in seen if p == "/api/pages/info" and b["pageId"] in ("p-diary", "p-ferry")]
    # Another agent has nothing from this yes.
    assert ask(env, "docmost", "pages", {"space": "Home"}, agent="other")[0]["reason"] == "no_access"
    assert ask(env, "docmost", "ask", {"space": "Home"})[0]["reason"] == "approved"


def test_a_page_moved_out_of_the_space_is_not_read(env, docmost, monkeypatch):
    ask(env, "docmost", "ask", {"space": "Home"})
    approve(env)
    assert ask(env, "docmost", "pages", {"space": "Home"})[0]["done"]    # the list is now cached
    monkeypatch.setitem(PAGES, "p-bins", ("s-private", "Moved, and private now."))
    out, _, _ = ask(env, "docmost", "read", {"space": "Home", "page": "p-bins"})
    assert out["done"] is False and "private now" not in json.dumps(out)


def test_denied_and_revoked(env, docmost):
    ask(env, "docmost", "ask", {"space": "Home"})
    status, body, line = approve(env, "deny")
    assert status == 200 and line["event"] == "denied" and hg.load(env)["grants"] == {}
    assert ask(env, "docmost", "pages", {"space": "Home"})[0]["reason"] == "no_access"
    ask(env, "docmost", "ask", {"space": "Home"})
    approve(env)
    assert ask(env, "docmost", "pages", {"space": "Home"})[0]["done"]
    assert hc.revoke(env, "house", "s-plans", "gary") is None            # it never had that one
    line = hc.revoke(env, "house", "s-home", "gary")
    assert line["event"] == "revoked" and line["by"] == "gary" and line["label"] == "Read the Docmost space Home"
    assert hg.load(env)["grants"] == {}
    out, _, _ = ask(env, "docmost", "pages", {"space": "Home"})
    assert out["reason"] == "no_access"                                  # at once, cached list or not
    assert ask(env, "docmost", "read", {"space": "Home", "page": "p-wifi"})[0]["reason"] == "no_access"
    words = [i["text"] for i in hg.notification_items(env, GARY, {}, hg.time.time(), 0) if i["type"] == "update"]
    assert any(w.startswith("Access taken away") for w in words) and any(w.startswith("Approved: it can read") for w in words)


def test_the_configured_spaces_are_the_outer_limit(env, docmost):
    seen, conf = docmost
    # Not on offer: cannot be asked for, and even a yes written into the store by hand opens nothing.
    out, req, _ = ask(env, "docmost", "ask", {"space": "Private"})
    assert out["reason"] == "unknown" and req is None and "no Docmost space called Private" in out["tell"]
    data = hg.load(env)
    data["grants"] = {"house": {"s-private": {"name": "Private", "by": "gary", "ts": 1}}}
    hg.save(env, data)
    assert ask(env, "docmost", "pages", {"space": "Private"})[0]["reason"] == "unknown"
    assert ask(env, "docmost", "read", {"space": "private", "page": "p-diary"})[0]["reason"] == "unknown"
    assert not [b for p, b in seen if p == "/api/pages/info"]
    # Approved, then taken off the list in the file: the yes stops counting, with no restart.
    ask(env, "docmost", "ask", {"space": "Home"})
    approve(env)
    assert ask(env, "docmost", "pages", {"space": "Home"})[0]["done"]
    conf(spaces="plans")
    assert ask(env, "docmost", "pages", {"space": "Home"})[0]["reason"] == "unknown"
    assert [s["space"] for s in ask(env, "docmost", "spaces")[0]["spaces"]] == ["Holiday Plans"]
    # Asked while on offer, taken off before the answer: Approve gives nothing.
    ask(env, "docmost", "ask", {"space": "plans"})
    conf(spaces="Home")
    status, body, line = approve(env)
    assert status == 409 and line["event"] == "failed" and "s-plans" not in hg.load(env)["grants"].get("house", {})


def test_a_read_only_agent_cannot_ask_for_a_space(env, docmost):
    out, req, line = ask(env, "docmost", "ask", {"space": "Home"}, READ_ONLY_DEF)
    assert out["reason"] == "read_only" and req is None and line["event"] == "refused_read_only"
    assert ask(env, "docmost", "spaces", None, READ_ONLY_DEF)[0]["done"]


def test_asking_shares_the_gates_limits_and_reads_have_their_own(env, docmost, monkeypatch):
    seen, conf = docmost
    conf(spaces="Home, plans, private")
    monkeypatch.setattr(hg, "ASKS_PER_DAY", 2)
    assert ask(env, "docmost", "ask", {"space": "Home"})[0]["asked"]
    assert ask(env, "docmost", "ask", {"space": "plans"})[0]["asked"]
    out, req, line = ask(env, "docmost", "ask", {"space": "private"})
    assert out["reason"] == "rate_limited" and req is None and line["event"] == "refused_limit"
    monkeypatch.setattr(hc, "DOCMOST_READS_PER_HOUR", 1)
    assert ask(env, "docmost", "spaces")[0]["done"]
    assert ask(env, "docmost", "spaces")[0]["reason"] == "rate_limited"


@pytest.mark.parametrize("action,args,word", [
    ("ask", {}, "space is needed"),
    ("ask", {"space": "Home", "url": "http://192.0.2.9"}, "unknown argument url"),
    ("pages", {"space": "Home", "query": "x"}, "query is 2 to 200"),
    ("pages", {"space": {"id": "s-home"}}, "space is text"),
    ("read", {"space": "Home"}, "page is needed"),
    ("read", {"space": "Home", "page": "p-wifi", "part": 0}, "part is a number"),
    ("read", {"space": "Home", "page": "p-wifi", "part": "2"}, "part is a number"),
    ("read", {"space": "Home", "page": "p-wifi", "format": "html"}, "unknown argument format"),
])
def test_docmost_bad_arguments(env, docmost, action, args, word):
    out, req, line = ask(env, "docmost", action, args)
    assert out["reason"] == "bad_arguments" and word in out["tell"] and docmost[0] == []


def test_docmost_not_answering_is_said_plainly(env):
    write(env, hc.DOCMOST_FILE, "DOCMOST_URL=http://127.0.0.1:9\nDOCMOST_EMAIL=logos@example.org\nDOCMOST_PASSWORD=x\nDOCMOST_SPACES=Home\n")
    out, _, line = ask(env, "docmost", "spaces")
    assert out["done"] is False and "did not answer" in out["tell"] and line["status"] == 0


# ── what whoever manages Logos sees, and the doors ───────────────────────────────────────────

def test_the_view_for_settings_calls_nothing(env, jelly, docmost):
    ask(env, "jellyseerr", "search", {"title": "made-up"})
    ask(env, "jellyseerr", "request", {"id": "movie:11", "asked_by": "Bela"})
    ask(env, "docmost", "ask", {"space": "Home"})
    approve(env)
    ask(env, "docmost", "ask", {"space": "plans"})
    calls = len(jelly), len(docmost[0])
    v = hc.view(env, {"house": "Household agent"})
    assert (len(jelly), len(docmost[0])) == calls
    assert v["jellyseerr"]["set_up"] and v["jellyseerr"]["per_day"] == hc.REQUESTS_PER_DAY
    assert [(r["title"], r["who"], r["asked_by"]) for r in v["jellyseerr"]["recent"]] == [("The Made-up Film (2021)", "Household agent", "Bela")]
    assert {k: v["docmost"][k] for k in ("set_up", "problem", "offered")} == {"set_up": True, "problem": "", "offered": ["Home", "plans"]}
    assert {f["id"]: f.get("saved", f.get("value")) for f in v["jellyseerr"]["setup"]}["key"] is True      # saved, never sent
    (a,) = v["agents"]
    assert a["name"] == "house" and a["requests_today"] == 1 and a["waiting"] == ["Holiday Plans"]
    assert [(s["id"], s["name"], s["by"]) for s in a["spaces"]] == [("s-home", "Home", "gary")]
    # The address is whoever manages Logos' own to see and change; a key or a password is never sent.
    assert API_KEY not in json.dumps(v) and "made-up-password" not in json.dumps(v)
    # An agent that no longer uses the gate keeps its row, so its space can still be taken away.
    assert [x["name"] for x in hc.view(env, {})["agents"]] == ["house"]


def test_through_the_gates_door_and_the_admins_doors(http, monkeypatch):  # noqa: F811
    make, env, who, pushed, audits, runs = http
    seen = []

    def handler(method, path, query, body, headers, raw):
        seen.append((method, path, body))
        if path == "/api/auth/login":
            return 200, {}, {}
        if path == "/api/spaces":
            return 200, {"data": {"items": SPACES}}, {}
        if path == "/api/v1/search":
            return 200, SEARCH, {}
        return 201, {}, {}
    srv, base = serve(handler)
    write(env, js.CONFIG_FILE, f"JELLYSEERR_URL={base}\nJELLYSEERR_API_KEY={API_KEY}\n")
    write(env, hc.DOCMOST_FILE, f"DOCMOST_URL={base}\nDOCMOST_EMAIL=logos@example.org\nDOCMOST_PASSWORD=x\nDOCMOST_SPACES=Home\n")
    t = hg.token_for("house", key=KEY)
    gate = lambda op, action, args=None, token=t, agent="house": ("POST", hg.PATH, {"agent": agent, "token": token, "op": op, "action": action, "args": args})
    res = run(make,
              gate("jellyseerr", "search", {"title": "made-up"}, token="wrong"),
              gate("jellyseerr", "search", {"title": "made-up"}, token=hg.token_for("mine", key=KEY), agent="mine"),   # a person's agent
              gate("jellyseerr", "search", {"title": "made-up"}),
              gate("jellyseerr", "request", {"id": "movie:11", "url": "http://192.0.2.9"}),
              gate("jellyseerr", "request", {"id": "movie:11"}),
              gate("docmost", "ask", {"space": "Home"}),
              ("GET", "/api/v2/homelab/connectors", None))
    assert [s for s, _ in res] == [403, 403, 200, 200, 200, 200, 200]
    assert res[3][1]["reason"] == "bad_arguments" and res[4][1]["done"] and res[5][1]["asked"] and len(pushed) == 1
    assert [s for s in seen if s[0] == "POST" and s[1] == "/api/v1/request"] == [("POST", "/api/v1/request", {"mediaType": "movie", "mediaId": 11})]
    assert [a[0][1] for a in audits] == ["homelab_jelly_look", "homelab_jelly_requested", "homelab_asked"]
    assert audits[1][1]["metadata"]["label"] == "Request in Jellyseerr: The Made-up Film (2021)"
    assert res[6][1]["agents"][0]["waiting"] == ["Home"] and runs.calls == []
    # Approve in Notifications, then take it away in Settings.
    rid = hg.pending(env)[0]["id"]
    (s, out), = run(make, ("POST", f"/api/v2/homelab/{rid}/approve", None))
    assert s == 200 and out["ok"] and "s-home" in hg.load(env)["grants"]["house"] and runs.calls == []
    res = run(make, ("DELETE", "/api/v2/homelab/spaces/house/s-plans", None),
              ("DELETE", "/api/v2/homelab/spaces/house/s-home", None),
              ("DELETE", "/api/v2/homelab/spaces/house/s-home", None))
    assert [s for s, _ in res] == [404, 200, 404] and hg.load(env)["grants"] == {}
    assert audits[-1][0][:2] == ("u1", "homelab_revoked")
    # A member sees and takes away nothing.
    who.update(id="u2", username="bela", role="user")
    res = run(make, ("GET", "/api/v2/homelab/connectors", None), ("DELETE", "/api/v2/homelab/spaces/house/s-home", None))
    assert [s for s, _ in res] == [403, 403]
    srv.shutdown()


def test_the_new_doors_need_a_login_and_csrf():
    from gateway.auth import middleware
    assert not any("connectors" in p or "spaces" in p for p in middleware._PUBLIC_PATHS)
    # Seeing a household's connectors, who of its agents uses a server, and taking a space away: its own admin too.
    assert hc.handle_view.admin_capability == hc.handle_revoke.admin_capability == hc.handle_more_access.admin_capability == "home_connectors"
    assert {h.admin_household for h in (hc.handle_view, hc.handle_revoke, hc.handle_more_access)} == {"route"}
    # Setting one up (address, key, test, remove, a new server): whoever manages Logos.
    assert hc.handle_setup.admin_capability == hc.handle_more.admin_capability == "homelab_approve"


def test_a_new_address_never_gets_the_saved_key(env):
    hc.save_setup(env, "jellyseerr", {"url": "http://192.168.0.9:5055", "key": "old-key"})
    with pytest.raises(hc.BadArgs, match="again"):
        hc.save_setup(env, "jellyseerr", {"url": "http://elsewhere.example:5055"})
    assert js.config(env)["url"] == "http://192.168.0.9:5055"                      # nothing was written
    hc.save_setup(env, "jellyseerr", {"url": "http://192.168.0.9:5055"})            # the same address: the key stays
    hc.save_setup(env, "jellyseerr", {"url": "http://192.168.0.7:5055", "key": "new-key"})
    assert js.config(env)["url"] == "http://192.168.0.7:5055" and "new-key" in str(js.config(env))


def test_lowering_the_menu_in_permissions_cancels_a_question_about_a_space(env, docmost):
    ask(env, "docmost", "ask", {"space": "Home"})
    assert [l["event"] for l in hg.cancel_open(env, "house", by="gary")] == ["cancelled"] and not hg.pending(env)


# ── the plugin, and how `up` tells it which connectors there are ─────────────────────────────

def test_up_names_the_connectors_that_are_set_up(repo, monkeypatch):  # noqa: F811
    r = _house_rt(repo, monkeypatch)
    monkeypatch.setattr(r, "_matrix_env", lambda agent, cur, home="": None)
    read = lambda: dict(l.split("=", 1) for l in r.env_file(r.load("house"), "logos-home-house").splitlines() if "=" in l)
    assert hg.CONNECTORS_ENV not in read()
    write(r.env, js.CONFIG_FILE, "JELLYSEERR_URL=http://192.0.2.30:5055\nJELLYSEERR_API_KEY=made-up-key\n")
    write(r.env, hc.DOCMOST_FILE, "DOCMOST_URL=http://192.0.2.31:3000\nDOCMOST_SPACES=Home\n")
    cur = read()
    assert cur[hg.CONNECTORS_ENV] == "jellyseerr,docmost"
    assert "192.0.2" not in json.dumps(cur) and "made-up-key" not in json.dumps(cur)        # names only in the sandbox


def test_the_plugin_offers_a_connectors_tools_only_when_it_is_set_up(monkeypatch, tmp_path):
    seen = []

    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            seen.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            body = b'{"done": true}'
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass
    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    p = plugin()
    monkeypatch.setattr(p, "HOME", str(tmp_path))
    for k in (p.TOKEN_ENV, p.URL_ENV, p.AGENT_ENV, p.CONNECTORS_ENV):
        monkeypatch.delenv(k, raising=False)
    tools = {}
    p.register(type("Ctx", (), {"register_tool": lambda self, **k: tools.__setitem__(k["name"], k)})())
    assert list(tools)[2:] == ["home_services", "home_service_call",       # added MCP servers (test_mcp_connectors.py)
                               "jellyseerr_search", "jellyseerr_request", "jellyseerr_requests", "docmost_spaces",
                               "docmost_space_ask", "docmost_space_pages", "docmost_space_read"]
    gate = f"{p.TOKEN_ENV}=tok\n{p.URL_ENV}=http://127.0.0.1:{srv.server_port}{hg.PATH}\n{p.AGENT_ENV}=house\n"
    (tmp_path / ".env").write_text(gate)
    assert tools["homelab_run"]["check_fn"]() and not any(t["check_fn"]() for n, t in tools.items() if "_" in n and not n.startswith("homelab"))
    (tmp_path / ".env").write_text(gate + f"{p.CONNECTORS_ENV}=jellyseerr\n")
    assert tools["jellyseerr_request"]["check_fn"]() and not tools["docmost_spaces"]["check_fn"]()
    # Only what the schema names is sent on; the gate checks it again.
    tools["jellyseerr_request"]["handler"]({"id": "movie:11", "seasons": None, "url": "http://192.0.2.9", "asked_by": "Bela"})
    tools["docmost_space_read"]["handler"]({"space": "Home", "page": "Wi-Fi", "part": 2})
    tools["jellyseerr_requests"]["handler"](None)
    srv.shutdown()
    assert seen == [
        {"agent": "house", "token": "tok", "op": "jellyseerr", "action": "request", "args": {"id": "movie:11", "asked_by": "Bela"}},
        {"agent": "house", "token": "tok", "op": "docmost", "action": "read", "args": {"space": "Home", "page": "Wi-Fi", "part": 2}},
        {"agent": "house", "token": "tok", "op": "jellyseerr", "action": "requests", "args": {}}]
    for name, tool in tools.items():
        schema = tool["schema"]
        assert schema["name"] == name and schema["parameters"]["additionalProperties"] is False and len(schema["description"]) < 420
    assert "ONLY when a person in this chat asked" in tools["jellyseerr_request"]["schema"]["description"]
    assert "ONLY when a person in this chat asked" in tools["docmost_space_ask"]["schema"]["description"]
    # Every tool is an action of the gate's fixed list, with the same argument names.
    for name, (op, action, _, properties, required) in p.CONNECTOR_TOOLS.items():
        spec = hc.ACTIONS[(op, action)][1]
        assert set(properties) == set(spec) and set(required) == {k for k, (_, needed) in spec.items() if needed}, name
    assert len(p.CONNECTOR_TOOLS) == len(hc.ACTIONS)


def test_the_soul_rule_is_three_lines_and_only_where_a_connector_is_set_up(repo, monkeypatch):  # noqa: F811
    from tests.unit.test_homelab_gate import REPO
    rule = (REPO / "souls/_shared/connectors.md").read_text()
    assert len(rule.splitlines()) == 3 and all(len(l) <= 118 for l in rule.splitlines())
    assert "Jellyseerr" not in (REPO / "souls/_shared/homelab.md").read_text()
    (repo / "agents" / "bela.yaml").write_text(PERSON)
    r = _house_rt(repo, monkeypatch)
    (repo / "souls/_shared/connectors.md").write_text(rule)
    assert "Jellyseerr" not in r.soul_text(r.load("house")) + r.soul_text(r.load("bela"))
    write(r.env, js.CONFIG_FILE, "JELLYSEERR_URL=http://192.0.2.30:5055\nJELLYSEERR_API_KEY=made-up-key\n")
    assert "ONLY when a person in this chat asked" in r.soul_text(r.load("house"))
    assert "ONLY when a person in this chat asked" in r.soul_text(r.load("bela"))
    assert "through the gate only" not in r.soul_text(r.load("bela"))    # the menu's rules are the household agent's


# ── a person's own agent: the connectors, and nothing else of the gate ───────────────────────

PERSON = HOUSE.replace("name: house", "name: bela").replace("display_name: Household agent", "display_name: Bela's agent") \
    .replace("role: household\n", "").replace("owners: [gary, bela]", "owners: [bela]").replace("homelab: {enabled: true, changes: true}\n", "")
PERSON_DEF = yaml.safe_load(PERSON)
BELA = {"username": "bela", "role": "user"}


def test_who_has_the_connectors_and_what_each_may_call():
    assert "homelab" not in PERSON_DEF and hg.person_of(PERSON_DEF) == "bela" and not hg.uses_gate(PERSON_DEF)
    assert hg.uses_connectors(PERSON_DEF) and hg.may_ask(PERSON_DEF) and not hg.may_change(PERSON_DEF)
    assert hg.ops_for(PERSON_DEF) == ("jellyseerr", "docmost", "mcp")    # never "menu" or "run"
    assert hg.ops_for(HOUSE_DEF) == ("menu", "run", "jellyseerr", "docmost", "mcp") and hg.person_of(HOUSE_DEF) == ""
    assert hg.may_ask(HOUSE_DEF) and not hg.may_ask(READ_ONLY_DEF) and hg.uses_connectors(READ_ONLY_DEF)
    with_menu_keys = {**PERSON_DEF, "homelab": {"enabled": True, "changes": True}}       # the menu is never a person's agent's
    assert hg.ops_for(with_menu_keys) == ("jellyseerr", "docmost", "mcp") and not hg.uses_gate(with_menu_keys)
    for other in ({**PERSON_DEF, "connectors": False}, {**PERSON_DEF, "sandbox": False}, {**PERSON_DEF, "role": "test"},
                  {**PERSON_DEF, "owners": ["bela", "gary"]}, {**PERSON_DEF, "owners": []},
                  {**HOUSE_DEF, "homelab": {"enabled": False}}, {}, None):
        assert hg.ops_for(other) == () and not hg.uses_connectors(other) and not hg.may_ask(other), other


def test_a_persons_agent_is_refused_the_menu_inside_the_gate_too(env):
    """Not only at the door: the menu's own functions refuse an agent without the gate, so no other way into them
    reaches an action."""
    write_menu(env)
    runs = []
    out, req, line = hg.act(env, "bela", PERSON_DEF, "jellyfin_health", ADMINS, runner=lambda a, e: runs.append(a) or {"ok": True, "status": 200, "text": "x"})
    assert out["done"] is False and out["reason"] == "not_allowed" and req is None and runs == []
    assert line["event"] == "refused_not_allowed" and line["action"] == "jellyfin_health"
    out, req, _ = hg.act(env, "bela", PERSON_DEF, "restart_jellyfin", ADMINS)
    assert out["reason"] == "not_allowed" and req is None and not hg.pending(env)
    menu = hg.menu_for(env, "bela", PERSON_DEF)
    assert menu["actions"] == [] and "jellyfin" not in json.dumps(menu)
    assert hc.handle(env, "x", {"name": "x", "owners": ["a", "b"]}, "jellyseerr", "search", {"title": "x"}, ADMINS)[0]["reason"] == "not_allowed"


def test_a_persons_agent_has_the_same_limits_and_its_person_is_who_asked(env, jelly, monkeypatch):
    out, _, _ = ask(env, "jellyseerr", "search", {"title": "made-up"}, PERSON_DEF, agent="bela")
    assert out["done"] and len(out["results"]) == 4
    # Whatever it says about who asked, its one person is written down, and marked as known.
    out, req, line = ask(env, "jellyseerr", "request", {"id": "movie:11", "asked_by": "Gary"}, PERSON_DEF, agent="bela")
    assert out["done"] and req is None and line["for"] == "bela" and line["for_known"] is True and line["agent"] == "bela"
    (item,) = [i for i in hg.notification_items(env, GARY, {"bela": "Bela's agent"}, hg.time.time(), 0) if "Made-up Film" in i["title"]]
    assert item["text"].endswith("· for bela") and "says" not in item["text"]
    # The household agent's word stays a claim.
    ask(env, "jellyseerr", "search", {"title": "made-up"})
    line = ask(env, "jellyseerr", "request", {"id": "tv:21", "asked_by": "Gary"})[2]
    assert line["for"] == "Gary" and "for_known" not in line
    # The same checks: an id from another agent's search, bad arguments, the day's limit (its own count).
    assert ask(env, "jellyseerr", "request", {"id": "tv:21"}, PERSON_DEF, agent="other-person")[0]["reason"] == "search_first"
    assert ask(env, "jellyseerr", "request", {"id": "tv:21", "url": "http://192.0.2.9"}, PERSON_DEF, agent="bela")[0]["reason"] == "bad_arguments"
    monkeypatch.setattr(hc, "REQUESTS_PER_DAY", 2)
    assert ask(env, "jellyseerr", "request", {"id": "tv:21", "seasons": [1]}, PERSON_DEF, agent="bela")[0]["done"]
    out, _, line = ask(env, "jellyseerr", "request", {"id": "tv:21", "seasons": [2]}, PERSON_DEF, agent="bela")
    assert out["reason"] == "rate_limited" and line["event"] == "refused_limit"
    v = hc.view(env, {"bela": "Bela's agent", "house": "Household agent"}, off={"bela": "read"})
    assert [(a["name"], a["requests_today"], a["lowered"]) for a in v["agents"]] == [("bela", 2, "read"), ("house", 1, "")]
    assert sorted((r["agent"], r["asked_by"], r["known"]) for r in v["jellyseerr"]["recent"]) == [
        ("bela", "bela", True), ("bela", "bela", True), ("house", "Gary", False)]


def test_a_persons_agents_space_is_approved_by_its_person_or_an_admin(env, docmost):
    out, req, _ = ask(env, "docmost", "ask", {"space": "Home", "asked_by": "Gary"}, PERSON_DEF, agent="bela")
    assert out["asked"] and req["person"] == "bela" and req["approvers"] == ["gary", "bela"] and "says" not in req["about"]
    assert "Gary or Bela" in out["tell"]
    # Its person sees the card (and nothing else of the gate's); someone else does not, and cannot answer.
    write_menu(env)
    hg.act(env, "house", HOUSE_DEF, "restart_jellyfin", ADMINS)          # a menu change, waiting for an admin
    cards = hg.notification_items(env, BELA, {"bela": "Bela's agent"}, hg.time.time(), 0)
    assert [(c["type"], c["title"]) for c in cards] == [("needs", "Bela's agent wants to: Read the Docmost space Home")]
    assert hg.notification_items(env, {"username": "sam", "role": "user"}, {}, hg.time.time(), 0) == []
    assert len([c for c in hg.notification_items(env, GARY, {}, hg.time.time(), 0) if c["type"] == "needs"]) == 2
    rid = req["id"]
    change = next(r["id"] for r in hg.pending(env) if r["kind"] == "change")
    assert hg.decide(env, rid, "approve", {"username": "sam", "role": "user"})[0] == 403
    assert hg.decide(env, change, "approve", BELA, runner=lambda a, e: 1 / 0)[0] == 403      # never a menu change
    status, body, line = hg.decide(env, rid, "approve", BELA)
    assert status == 200 and line["event"] == "granted" and line["by"] == "bela"
    assert hg.load(env)["grants"]["bela"]["s-home"]["by"] == "bela" and "house" not in hg.load(env)["grants"]
    assert ask(env, "docmost", "pages", {"space": "Home"}, PERSON_DEF, agent="bela")[0]["done"]
    assert ask(env, "docmost", "pages", {"space": "Home"})[0]["reason"] == "no_access"      # the household agent has not
    # An admin may answer as well; and the household agent's own question is still the admins' alone.
    out, req, _ = ask(env, "docmost", "ask", {"space": "plans"}, PERSON_DEF, agent="bela")
    assert hg.decide(env, req["id"], "deny", GARY)[0] == 200
    out, req, _ = ask(env, "docmost", "ask", {"space": "Home"})
    assert "person" not in req and req["approvers"] == ["gary"]
    assert hg.decide(env, req["id"], "approve", BELA)[0] == 403
    # A question whose ``person`` is someone else's: not theirs to answer.
    out, req, _ = ask(env, "docmost", "ask", {"space": "plans"}, {**PERSON_DEF, "name": "sam", "owners": ["sam"]}, agent="sam")
    assert hg.decide(env, req["id"], "approve", BELA)[0] == 403


def test_a_persons_agent_at_the_door(http, repo, monkeypatch):  # noqa: F811
    make, env, who, pushed, audits, runs = http
    (repo / "agents" / "bela.yaml").write_text(PERSON)
    (repo / "agents" / "optout.yaml").write_text(PERSON.replace("name: bela", "name: optout") + "connectors: false\n")
    seen = []

    def handler(method, path, query, body, headers, raw):
        seen.append((method, path, body))
        if path == "/api/auth/login":
            return 200, {}, {}
        if path == "/api/spaces":
            return 200, {"data": {"items": SPACES}}, {}
        return (200, SEARCH, {}) if path == "/api/v1/search" else (201, {}, {})
    srv, base = serve(handler)
    write(env, js.CONFIG_FILE, f"JELLYSEERR_URL={base}\nJELLYSEERR_API_KEY={API_KEY}\n")
    write(env, hc.DOCMOST_FILE, f"DOCMOST_URL={base}\nDOCMOST_EMAIL=logos@example.org\nDOCMOST_PASSWORD=x\nDOCMOST_SPACES=Home\n")
    t = hg.token_for("bela", key=KEY)
    gate = lambda op, action=None, args=None, agent="bela", token=t: ("POST", hg.PATH, {"agent": agent, "token": token, "op": op, "action": action, "args": args})
    res = run(make,
              gate("menu"),
              gate("run", "jellyfin_health"),                            # a read from the household agent's menu
              gate("run", "restart_jellyfin"),                           # a change from it
              gate("delete_everything"),
              gate("jellyseerr", "search", {"title": "made-up"}, agent="optout", token=hg.token_for("optout", key=KEY)),
              gate("jellyseerr", "search", {"title": "made-up"}, token=hg.token_for("house", key=KEY)),   # another agent's token
              gate("jellyseerr", "search", {"title": "made-up"}),
              gate("jellyseerr", "request", {"id": "movie:11", "asked_by": "Gary"}),
              gate("docmost", "ask", {"space": "Home"}),
              ("GET", "/api/v2/homelab/connectors", None))
    assert [s for s, _ in res] == [403, 403, 403, 400, 403, 403, 200, 200, 200, 200]
    for _, out in res[:3]:
        assert out["reason"] == "not_allowed" and "actions" not in out and "jellyfin" not in json.dumps(out).lower()
    assert runs.calls == [] and len(pushed) == 1                         # nothing of the menu ran or was asked
    assert [r["kind"] for r in hg.pending(env)] == ["space"]
    assert [a[0][1] for a in audits] == ["homelab_refused_not_allowed"] * 3 + ["homelab_jelly_look", "homelab_jelly_requested", "homelab_asked"]
    assert audits[4][1]["metadata"]["for"] == "bela"
    assert res[7][1]["done"] and res[8][1]["asked"]
    shown = {a["name"]: a for a in res[9][1]["agents"]}
    assert set(shown) == {"bela", "house"} and shown["bela"]["waiting"] == ["Home"] and shown["bela"]["requests_today"] == 1
    assert res[9][1]["jellyseerr"]["recent"][0]["known"] is True
    # Its person, who does not manage Logos, approves it in Notifications; they still cannot see Settings › Home connectors.
    who.update(id="u2", username="bela", role="user")
    rid = hg.pending(env)[0]["id"]
    res = run(make, ("POST", f"/api/v2/homelab/{rid}/approve", None), ("GET", "/api/v2/homelab/connectors", None),
              ("DELETE", "/api/v2/homelab/spaces/bela/s-home", None))
    assert [s for s, _ in res] == [200, 403, 403] and "s-home" in hg.load(env)["grants"]["bela"]
    srv.shutdown()


def test_up_gives_a_persons_agent_the_one_path_and_no_menu_tools(repo, monkeypatch):  # noqa: F811
    (repo / "agents" / "bela.yaml").write_text(PERSON)
    (repo / "agents" / "optout.yaml").write_text(PERSON.replace("name: bela", "name: optout") + "connectors: false\n")
    r = _house_rt(repo, monkeypatch)
    monkeypatch.setattr(r, "_matrix_env", lambda agent, cur, home="": None)
    read = lambda n: dict(l.split("=", 1) for l in r.env_file(r.load(n), f"logos-home-{n}").splitlines() if "=" in l)
    rules = lambda n: yaml.safe_load(r.policy_path(n, r.load(n)).read_text())["network_policies"]
    # Nothing set up on the machine: a person's agent has nothing of the gate, as before.
    assert hg.TOKEN_ENV not in read("bela") and "homelab_gate" not in rules("bela")
    write(r.env, js.CONFIG_FILE, "JELLYSEERR_URL=http://192.0.2.30:5055\nJELLYSEERR_API_KEY=made-up-key\n")
    cur = read("bela")
    from gateway import agent_runtime as art
    assert cur[hg.TOKEN_ENV] == hg.token_for("bela", key=art._sibling("alert_text").key(r.env)) and cur[hg.CONNECTORS_ENV] == "jellyseerr" and cur[hg.CONNECTORS_ONLY_ENV] == "1"
    assert rules("bela")["homelab_gate"]["endpoints"][0]["rules"] == [{"allow": {"method": "POST", "path": hg.PATH}}]
    assert hg.CONNECTORS_ONLY_ENV not in read("house") and read("house")[hg.CONNECTORS_ENV] == "jellyseerr"
    assert hg.TOKEN_ENV not in read("optout") and "homelab_gate" not in rules("optout")


def test_the_plugin_of_a_persons_agent_offers_no_menu_tools(monkeypatch, tmp_path):
    p = plugin()
    monkeypatch.setattr(p, "HOME", str(tmp_path))
    for k in (p.TOKEN_ENV, p.URL_ENV, p.AGENT_ENV, p.CONNECTORS_ENV, p.ONLY_ENV):
        monkeypatch.delenv(k, raising=False)
    tools = {}
    p.register(type("Ctx", (), {"register_tool": lambda self, **k: tools.__setitem__(k["name"], k)})())
    (tmp_path / ".env").write_text(f"{p.TOKEN_ENV}=tok\n{p.URL_ENV}=http://127.0.0.1:9{hg.PATH}\n{p.AGENT_ENV}=bela\n"
                                   f"{p.CONNECTORS_ENV}=jellyseerr,docmost\n{p.ONLY_ENV}=1\n")
    on = sorted(n for n, t in tools.items() if t["check_fn"]())
    assert on == sorted(p.CONNECTOR_TOOLS) and "homelab_run" not in on and "homelab_actions" not in on
    assert p.ONLY_ENV == hg.CONNECTORS_ONLY_ENV and p.CONNECTORS_ENV == hg.CONNECTORS_ENV


def test_a_connector_is_set_up_from_the_page(env, jelly, docmost):
    base = dict(l.split("=", 1) for l in (hg.config_dir(env) / js.CONFIG_FILE).read_text().splitlines() if "=" in l)["JELLYSEERR_URL"]
    (hg.config_dir(env) / js.CONFIG_FILE).unlink()
    assert hc.test_setup(env, "jellyseerr") == {"ok": False, "words": "Not set up yet."}
    hc.save_setup(env, "jellyseerr", {"url": base, "key": "wrong-key"})
    path = hg.config_dir(env) / js.CONFIG_FILE
    assert oct(path.stat().st_mode & 0o777) == "0o600" and js.status(env)["set_up"]
    assert hc.test_setup(env, "jellyseerr") == {"ok": False, "words": "It refused the API key."}
    hc.save_setup(env, "jellyseerr", {"key": API_KEY})
    assert hc.test_setup(env, "jellyseerr") == {"ok": True, "words": "Connected."}
    hc.save_setup(env, "jellyseerr", {"url": base + "/", "key": ""})            # an empty secret keeps the one saved
    assert js.config(env)["key"] == API_KEY and hc.test_setup(env, "jellyseerr")["ok"]
    view = {f["id"]: f for f in hc.setup_view(env, "jellyseerr")}
    assert view["url"]["value"] == base.rstrip("/") and view["key"] == {"id": "key", "label": "API key", "kind": "secret", "saved": True}
    hc.save_setup(env, "jellyseerr", {"url": "http://192.0.2.1:9", "key": API_KEY})    # a new address: its key typed with it
    assert hc.test_setup(env, "jellyseerr")["words"] == "It did not answer at that address."
    for bad in ({}, {"url": "ftp://192.0.2.1"}, {"url": "http://u:p@192.0.2.1"}, {"url": "http://192.0.2.1\nX=1"}, {"key": 3}, {"other": "x"}, None):
        with pytest.raises(hc.BadArgs):
            hc.save_setup(env, "jellyseerr", bad)
    with pytest.raises(hc.BadArgs):
        hc.save_setup(env, "nothing", {"url": base})

    # Docmost: the other lines of its file stay (the web reader's own settings are in it too)
    path = hg.config_dir(env) / hc.DOCMOST_FILE
    before = path.read_text()
    assert hc.test_setup(env, "docmost") == {"ok": True, "words": "Connected. 2 spaces found."}
    hc.save_setup(env, "docmost", {"spaces": " Home ,  Nowhere, Home "})
    after = path.read_text()
    assert "DOCMOST_SPACES=Home, Nowhere" in after and all(l in after for l in before.splitlines() if not l.startswith("DOCMOST_SPACES"))
    assert hc.test_setup(env, "docmost") == {"ok": False, "words": "Connected, but it has no space named Nowhere."}
    fields = {f["id"]: f for f in hc.setup_view(env, "docmost")}
    assert fields["password"] == {"id": "password", "label": "Password", "kind": "secret", "saved": True} and fields["spaces"]["value"] == "Home, Nowhere"
    assert "made-up-password" not in json.dumps(hc.setup_view(env, "docmost"))


def test_a_config_problem_is_said_without_setting_names():
    assert hc.plain_problem("DOCMOST_EMAIL and DOCMOST_PASSWORD are needed") == "The email and password are missing."
    assert hc.plain_problem("JELLYSEERR_API_KEY is missing") == "The API key is missing."
    assert "http://" in hc.plain_problem("JELLYSEERR_URL must be http:// or https:// with a host and no login")
    assert hc.plain_problem("") == ""


def test_the_daily_limit_is_set_on_the_page_and_a_connector_can_be_disconnected(env, jelly, docmost):
    assert hc.per_day(env) == hc.REQUESTS_PER_DAY
    limit = {f["id"]: f for f in hc.setup_view(env, "jellyseerr")}["per_day"]
    assert limit["value"] == str(hc.REQUESTS_PER_DAY) and (limit["least"], limit["most"]) == (1, 50)
    hc.save_setup(env, "jellyseerr", {"per_day": "2"})
    assert hc.per_day(env) == 2 and js.status(env)["set_up"]
    for _ in range(2):
        ask(env, "jellyseerr", "search", {"title": "made-up"})
        assert ask(env, "jellyseerr", "request", {"id": "movie:11"})[0].get("done") is True
    ask(env, "jellyseerr", "search", {"title": "made-up"})
    refused = ask(env, "jellyseerr", "request", {"id": "movie:11"})[0]
    assert refused.get("done") is False                                  # the third of a day of two
    for bad in ("0", "51", "many", "-1"):
        with pytest.raises(hc.BadArgs):
            hc.save_setup(env, "jellyseerr", {"per_day": bad})
    # Disconnect: Jellyseerr's file goes; Docmost keeps its login (the web reader's too) and offers no space
    hc.remove_setup(env, "jellyseerr")
    assert not (hg.config_dir(env) / js.CONFIG_FILE).exists() and not js.status(env)["set_up"]
    hc.remove_setup(env, "jellyseerr")                                   # twice is fine
    hc.remove_setup(env, "docmost")
    text = (hg.config_dir(env) / hc.DOCMOST_FILE).read_text()
    assert "DOCMOST_SPACES" not in text and "DOCMOST_PASSWORD=" in text and not hc.docmost_status(env)["set_up"]


# ── one set-up per household ─────────────────────────────────────────────────────────────────
def test_each_household_has_its_own_set_up(env):
    """The first household keeps the config folder; another has its own folder, so neither sees the other's."""
    other = hg.household_env(env, "rivers")
    assert hg.household_env(env, "household") is env and hg.household_env(env, "") is env
    assert hg.household_env(env, "../etc") is env                          # not an id: never a path of its choosing
    assert hg.connector_dir(other) == hg.config_dir(env) / "households" / "rivers"
    hc.save_setup(other, "jellyseerr", {"url": "http://films.example:5055", "key": API_KEY})
    assert hg.connectors_set_up(other) == ["jellyseerr"] and hg.connectors_set_up(env) == []
    assert js.config(other)["url"] == "http://films.example:5055"
    assert not (hg.config_dir(env) / "jellyseerr").exists()
    assert oct((hg.connector_dir(other) / "jellyseerr").stat().st_mode & 0o777) == "0o600"
    hc.save_setup(env, "jellyseerr", {"url": "http://other.example:5055", "key": "another-key", "per_day": "3"})
    assert hc.per_day(env) == 3 and hc.per_day(other) == hc.REQUESTS_PER_DAY
    hc.remove_setup(other, "jellyseerr")
    assert hg.connectors_set_up(other) == [] and hg.connectors_set_up(env) == ["jellyseerr"]


def test_a_space_question_is_checked_against_its_own_household(env):
    other = hg.household_env(env, "rivers")
    hc.save_setup(other, "docmost", {"url": "http://docs.example", "email": "reader@example.com", "password": "made-up",
                                     "spaces": "Recipes"})
    req = {"kind": "space", "space_name": "Recipes", "space_slug": "recipes"}
    assert hc.still_offered(env, {**req, "household": "rivers"})
    assert not hc.still_offered(env, req)                                  # the first household offers none


def test_the_view_lists_only_the_households_agents(env):
    out = hc.view(env, {"alex-agent": "Alex's agent"}, only={"alex-agent"})
    assert [a["name"] for a in out["agents"]] == ["alex-agent"]


def test_a_households_folder_is_its_owners_only(env):
    other = hg.household_env(env, "rivers")
    hc.save_setup(other, "jellyseerr", {"url": "http://films.example:5055", "key": API_KEY})
    assert oct(hg.connector_dir(other).stat().st_mode & 0o777) == "0o700"
