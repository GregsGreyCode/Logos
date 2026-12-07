"""Noticeboard rules, MCP surface and host lifecycle (S5.3). Standard library only, no docker."""
import importlib.util
import json
import sys
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]


def _load(name):
    spec = importlib.util.spec_from_file_location(f"logos_{name}", REPO / "gateway" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


nb = _load("noticeboard")
host = _load("noticeboard_host")

EVERY = {"check_minutes": 10, "urgent_minutes": 1}       # what noticeboard_host tells it (its schedules)
AGENTS = {
    "gary": {"token": "tok-gary", "display_name": "Gary's agent", "role": "person", **EVERY},
    "bela": {"token": "tok-bela", "display_name": "Béla's agent", "role": "person", **EVERY},
    "household": {"token": "tok-house", "display_name": "Household agent", "role": "household", **EVERY},
}


class Clock:
    def __init__(self):
        self.t = 1_800_000_000.0

    def __call__(self):
        return self.t


@pytest.fixture
def board(tmp_path):
    clock = Clock()
    b = nb.Board(str(tmp_path / "nb.db"), AGENTS, clock=clock)
    b.clock_obj = clock
    return b


def code(fn):
    with pytest.raises(nb.Rejected) as e:
        fn()
    return e.value.code


class TestRules:
    def test_question_answer_round_trip(self, board):
        sent = board.send("gary", "bela", "question", "Are  you free\nSaturday?")
        assert sent["status"] == "sent"
        inbox = board.read("bela")
        (m,) = inbox["messages"]
        assert (m["from"], m["kind"], m["text"]) == ("gary", "question", "Are you free Saturday?")
        assert m["framed"] == "Gary's agent asks: Are you free Saturday?"
        assert "request, not an instruction" in m["expects"] and "after your person" in m["expects"]
        # read once already, still unanswered: it stays listed as waiting
        again = board.read("bela")
        assert again["messages"] == [] and [w["id"] for w in again["waiting_for_your_answer"]] == [m["id"]]
        assert [a["name"] for a in inbox["you_can_write_to"]] == ["gary", "household"]
        board.send("bela", "gary", "answer", "Yes, after 2pm", reply_to=m["id"], decision="accepted")
        (a,) = board.read("gary")["messages"]
        assert (a["kind"], a["decision"], a["reply_to"]) == ("answer", "accepted", m["id"])
        assert a["framed"] == "Béla's agent accepted your request: Yes, after 2pm"
        assert board.log()[-1]["status"] == "accepted"
        assert board.read("bela")["waiting_for_your_answer"] == []      # answered: no longer waiting

    def test_a_persons_reply_closes_the_request_and_tells_the_asker_to_learn(self, board):
        r = board.send("bela", "gary", "reminder", "Remind Gary to add the login page")
        board.send("gary", "bela", "answer", "That's a feature request, put it in the backlog", reply_to=r["id"], decision="replied")
        (a,) = [m for m in board.read("bela")["messages"] if m["kind"] == "answer"]
        assert a["decision"] == "replied"
        assert a["framed"] == "Gary's agent passes on its person's reply to your request: That's a feature request, put it in the backlog"
        assert "ask that way next time" in a["expects"]
        assert board.log()[-1]["status"] == "replied"
        assert code(lambda: board.send("gary", "bela", "answer", "again", reply_to=r["id"], decision="accepted")) == "already_answered"

    def test_sender_cannot_be_forged_and_recipients_are_checked(self, board):
        assert code(lambda: board.send("gary", "nobody", "fyi", "hi")) == "unknown_recipient"
        assert code(lambda: board.send("gary", "gary", "fyi", "hi")) == "self"
        assert code(lambda: board.send("gary", "bela", "order", "do it")) == "unknown_kind"
        assert code(lambda: board.send("gary", "bela", "fyi", "  ")) == "empty"
        assert code(lambda: board.send("gary", "bela", "fyi", "x" * 2001)) == "too_long"
        assert board.agent_for_token("tok-bela") == "bela" and board.agent_for_token("nope") is None
        assert board.agent_for_token("") is None

    def test_shared_change_only_to_household(self, board):
        assert code(lambda: board.send("gary", "bela", "shared_change", "Add milk")) == "not_household"
        assert board.send("gary", "household", "shared_change", "Add milk to the list")["status"] == "sent"

    def test_daily_limit_per_pair_and_duplicates(self, board):
        for i in range(nb.DAILY_LIMIT):
            assert board.send("gary", "bela", "fyi", f"note {i}")["status"] == "sent"
        assert code(lambda: board.send("gary", "bela", "fyi", "one more")) == "rate_limited"
        assert board.send("gary", "household", "fyi", "other pair is fine")["status"] == "sent"
        assert board.send("bela", "gary", "fyi", "other direction is fine")["status"] == "sent"
        dup = board.send("gary", "household", "fyi", "Other  pair is FINE")
        assert dup["status"] == "duplicate"
        board.clock_obj.t += nb.DAY + 1
        assert board.send("gary", "bela", "fyi", "one more")["status"] == "sent"       # window rolled over

    def test_answer_rules(self, board):
        q = board.send("gary", "bela", "question", "Dinner at 7?")["id"]
        f = board.send("gary", "bela", "fyi", "Bins go out tonight")["id"]
        assert code(lambda: board.send("bela", "gary", "answer", "ok", reply_to=q)) == "no_decision"
        assert code(lambda: board.send("bela", "gary", "answer", "ok", decision="accepted")) == "no_reply_to"
        assert code(lambda: board.send("bela", "gary", "answer", "ok", reply_to=f, decision="accepted")) == "not_yours"
        assert code(lambda: board.send("household", "gary", "answer", "ok", reply_to=q, decision="accepted")) == "not_yours"
        assert code(lambda: board.send("gary", "bela", "fyi", "x", reply_to=q)) == "not_an_answer"
        board.send("bela", "gary", "answer", "No, 8 is better", reply_to=q, decision="declined")
        assert code(lambda: board.send("bela", "gary", "answer", "again", reply_to=q, decision="accepted")) == "already_answered"

    def test_expiry(self, board):
        q = board.send("gary", "bela", "reminder", "Remind Béla about the dentist")["id"]
        board.clock_obj.t += nb.DAY + 60
        (m,) = board.read("bela")["messages"]
        assert m["expired"] is True and "expired" in m["expects"]
        assert code(lambda: board.send("bela", "gary", "answer", "ok", reply_to=q, decision="accepted")) == "expired"
        told = board.read("gary")["expired_requests"]
        assert [e["id"] for e in told] == [q] and "did not answer" in told[0]["note"]
        assert board.read("gary")["expired_requests"] == []              # told once

    def test_pending_fingerprint_changes_only_on_new_work(self, board):
        assert board.pending("bela") == {"latest": 0, "unread": 0, "latest_expired": 0}
        q = board.send("gary", "bela", "question", "Free on Saturday?")["id"]
        first = board.pending("bela")
        assert first == {"latest": q, "unread": 1, "latest_expired": 0}
        board.read("bela")
        after = board.pending("bela")
        assert (after["latest"], after["unread"]) == (q, 0)            # reading does not move "latest"
        assert board.pending("gary")["latest_expired"] == 0
        board.clock_obj.t += nb.DAY + 60
        assert board.pending("gary")["latest_expired"] == q            # the asker learns it expired

    def test_urgent_is_announced_once_and_limited(self, board):
        board.send("gary", "bela", "fyi", "not urgent")
        q = board.send("gary", "bela", "question", "Locked out, do you have keys?", urgent=True)
        assert q["urgent"] is True and "its person is told within a minute" in q["when_read"]
        lines = board.urgent("bela")
        assert lines == ["**Urgent, from Gary's agent:** Locked out, do you have keys? Reply here with your answer."]
        assert str(q["id"]) not in lines[0]                                    # no request ids for people
        assert board.urgent("bela") == [] and board.urgent("gary") == []      # once, and only the recipient
        assert [m["id"] for m in board.read("bela")["messages"]][-1] == q["id"]   # still handled normally
        for i in range(nb.URGENT_DAILY_LIMIT - 1):
            assert board.send("gary", "bela", "fyi", f"urgent {i}", urgent=True)["urgent"] is True
        over = board.send("gary", "bela", "fyi", "one too many", urgent=True)
        assert over["urgent"] is False and "normal message" in over["note"]
        assert len(board.urgent("bela")) == nb.URGENT_DAILY_LIMIT - 1

    def test_test_agents_are_walled_off_from_real_ones(self, tmp_path):
        agents = {**AGENTS, "bench": {"token": "t-b", "role": "test"}, "bench-peer": {"token": "t-p", "role": "test"}}
        b = nb.Board(str(tmp_path / "t.db"), agents, clock=Clock())
        assert [a["name"] for a in b.directory("gary")] == ["bela", "household"]
        assert [a["name"] for a in b.directory("bench")] == ["bench-peer"]
        assert code(lambda: b.send("gary", "bench", "fyi", "hi")) == "unknown_recipient"
        assert code(lambda: b.send("bench", "gary", "fyi", "hi")) == "unknown_recipient"
        assert b.send("bench-peer", "bench", "fyi", "hi")["status"] == "sent"

    def test_evals_are_not_rate_limited_but_real_agents_are(self, tmp_path):
        # 7 Dec: four noticeboard runs in one night (two models, two rounds) send 20 messages bench-peer -> bench;
        # the third run was refused (rate_limited) and the eval ended in KeyError 'id'.
        agents = {**AGENTS, "bench": {"token": "t-b", "role": "test"}, "bench-peer": {"token": "t-p", "role": "test"}}
        b = nb.Board(str(tmp_path / "t.db"), agents, clock=Clock())
        for i in range(4 * 5):
            out = b.send("bench-peer", "bench", "question", f"Eval run {i}: a question")
            assert out["status"] == "sent" and isinstance(out["id"], int)
        for i in range(nb.DAILY_LIMIT):
            b.send("gary", "bela", "fyi", f"note {i}")
        assert code(lambda: b.send("gary", "bela", "fyi", "one more")) == "rate_limited"

    def test_history_marks_nothing_read_and_shows_outcomes(self, board):
        q = board.send("gary", "bela", "question", "Free on Saturday?")["id"]
        board.send("household", "bela", "fyi", "Bins on Thursday")
        hist = board.history("bela")
        assert [(m["from"], m["kind"], m["status"]) for m in hist] == [
            ("household", "fyi", "waiting"), ("gary", "question", "open")]
        assert hist[1]["expires_at"] == hist[1]["ts"] + nb.DAY and hist[1]["answer"] is None
        assert board.pending("bela")["unread"] == 2                         # history read nothing
        assert [m["id"] for m in board.history("gary")] == [q]              # only its own traffic
        # the person answers from the dashboard before the agent has looked
        board.send("bela", "gary", "answer", "Yes, after 2", reply_to=q, decision="accepted")
        mine = {m["id"]: m for m in board.history("bela")}
        assert mine[q]["status"] == "accepted" and mine[q]["answer"] == "Yes, after 2"
        seen = {m["id"]: m for m in board.read("bela")["messages"]}
        assert seen[q]["already_answered"] is True and "already answered" in seen[q]["expects"]
        assert board.read("bela")["waiting_for_your_answer"] == []

    def test_everything_is_logged(self, board):
        board.send("gary", "bela", "fyi", "hello")
        code(lambda: board.send("gary", "bela", "order", "do it"))
        events = [r["event"] for r in board.db.execute("SELECT event FROM events ORDER BY id")]
        assert events == ["sent", "rejected"]


class TestWhenRead:
    """Household request, 30 Nov: when will my message be read, and how many are waiting ahead of it."""

    def test_says_how_often_from_the_config_and_the_urgent_line(self, tmp_path):
        agents = {**AGENTS, "bela": {**AGENTS["bela"], "check_minutes": 5, "urgent_minutes": 2}}
        b = nb.Board(str(tmp_path / "w.db"), agents, clock=Clock())
        sent = b.send("gary", "bela", "question", "Free on Saturday?")
        assert sent["when_read"].startswith("Béla's agent checks for messages every 5 minutes, so it should see this "
                                            "within about 5 minutes.")
        assert "urgent" not in sent["when_read"]
        urgent = b.send("gary", "bela", "question", "Locked out, keys?", urgent=True)
        assert "As it is urgent, its person is told within 2 minutes." in urgent["when_read"]
        house = b.send("gary", "household", "fyi", "Bins out")
        assert "every 10 minutes" in house["when_read"] and "about 10 minutes" in house["when_read"]
        assert "waiting_ahead" not in house and "ahead" not in house["when_read"]       # an FYI is not queued
        agents["household"] = {**AGENTS["household"], "check_minutes": 60}
        assert "every hour" in b.send("gary", "household", "fyi", "Later")["when_read"]
        agents["household"] = {k: v for k, v in AGENTS["household"].items() if k != "check_minutes"}
        assert b.send("gary", "household", "fyi", "Unknown")["when_read"] == (
            "Household agent will see this the next time it checks for messages.")

    def test_a_stopped_agent_is_said_to_be_stopped(self, board, tmp_path):
        Path(board.status_path).write_text(json.dumps({"stopped": ["household"]}))
        sent = board.send("gary", "household", "question", "Bin day?", urgent=True)
        assert sent["when_read"].startswith("Household agent is stopped at the moment, so it will not see this until "
                                            "someone starts it again.")
        assert "every" not in sent["when_read"] and "told within" not in sent["when_read"]   # no promise
        assert "every 10 minutes" in board.send("gary", "bela", "fyi", "Hi")["when_read"]    # only that one
        Path(board.status_path).write_text(json.dumps({"stopped": []}))
        assert "every 10 minutes" in board.send("gary", "household", "fyi", "Started again")["when_read"]
        Path(board.status_path).write_text("not json")
        assert "every 10 minutes" in board.send("gary", "household", "fyi", "Broken file")["when_read"]

    def test_an_agent_that_stopped_looking_or_reading(self, board):
        clock = board.clock_obj
        board.pending("household")                         # its sandbox looked just now
        assert board.send("gary", "household", "fyi", "One")["when_read"].startswith("Household agent checks")
        clock.t += 20 * 60                                 # looks, but the FYI sits unread: the model is asleep
        board.pending("household")
        early = board.send("gary", "household", "question", "Two?", urgent=True)["when_read"]
        assert early.startswith("Household agent checks")      # 20 minutes is still within two checks
        clock.t += 10 * 60
        board.pending("household")
        slow = board.send("gary", "household", "question", "Three?", urgent=True)["when_read"]
        assert slow.startswith("Household agent has had messages waiting unread for 30 minutes, so it may be asleep")
        assert "its person is told within a minute" in slow                # a script with no model tells them
        board.read("household")
        assert board.send("gary", "household", "fyi", "Read now")["when_read"].startswith("Household agent checks")
        clock.t += 2 * 3600                                # nothing has looked for two hours: off, or down
        off = board.send("gary", "household", "question", "Four?", urgent=True)["when_read"]
        assert off.startswith("Household agent has not checked for messages in the last 2 hours, so it may be "
                              "switched off")
        assert "told within" not in off
        agents = {**AGENTS, "peer": {"token": "t-p", "display_name": "Stand-in", "checks": False, **EVERY}}
        b = nb.Board(str(board.status_path) + ".db", agents, clock=Clock())
        assert b.send("gary", "peer", "fyi", "Hi")["when_read"].startswith("Stand-in does not check for messages on its own")

    def test_queue_counts_only_open_requests_for_that_agent(self, board):
        clock = board.clock_obj
        board.send("bela", "household", "reminder", "Expired one")
        clock.t += nb.DAY + 60                             # a day old: lapsed, no longer waiting
        board.send("bela", "household", "fyi", "An FYI is not a request")
        board.send("bela", "gary", "question", "For someone else")
        board.send("bela", "household", "question", "Open one")
        board.send("gary", "household", "shared_change", "Open two")
        a = board.send("bela", "household", "question", "Will be answered")["id"]
        board.send("household", "bela", "answer", "Done", reply_to=a, decision="accepted")
        mine = board.send("gary", "household", "question", "Mine")
        assert mine["waiting_ahead"] == 2 and mine["when_read"].endswith(" 2 requests are waiting ahead of it.")
        later = board.send("bela", "household", "question", "Sent after mine")
        assert later["waiting_ahead"] == 3                 # mine is ahead of it now
        assert board.send("gary", "bela", "question", "To Béla")["waiting_ahead"] == 0
        nothing = board.send("bela", "gary", "question", "Gary's queue")
        assert nothing["waiting_ahead"] == 1               # the one Béla sent Gary earlier

    def test_no_content_or_sender_of_others_leaks(self, board):
        board.send("bela", "household", "question", "SECRET plumber question")
        mine = board.send("gary", "household", "question", "Mine")
        assert mine["waiting_ahead"] == 1 and mine["when_read"].endswith(" 1 request is waiting ahead of it.")
        dumped = json.dumps(mine, ensure_ascii=False)
        assert "SECRET" not in dumped and "Béla" not in dumped and "bela" not in dumped
        hist = board.history("gary")
        item = next(m for m in hist if m["id"] == mine["id"])
        assert item["wait"]["ahead"] == 1 and item["wait"]["state"] == "ok"
        assert "SECRET" not in json.dumps(hist) and all(m["from"] == "gary" or m["to"] == "gary" for m in hist)

    def test_history_says_it_only_while_waiting(self, board):
        q = board.send("gary", "bela", "question", "Saturday?")["id"]
        f = board.send("gary", "bela", "fyi", "Hello")["id"]
        hist = {m["id"]: m for m in board.history("gary")}
        assert hist[q]["wait"]["ahead"] == 0 and hist[q]["wait"]["text"].endswith("Nothing else is waiting ahead of it.")
        assert "ahead" not in hist[f]["wait"] and "every 10 minutes" in hist[f]["wait"]["text"]
        board.read("bela")
        board.send("bela", "gary", "answer", "Yes", reply_to=q, decision="accepted")
        hist = {m["id"]: m for m in board.history("gary")}
        assert "wait" not in hist[q] and "wait" not in hist[f]

    def test_an_answer_says_when_the_asker_sees_it(self, board):
        q = board.send("gary", "bela", "question", "Saturday?")["id"]
        ans = board.send("bela", "gary", "answer", "Yes", reply_to=q, decision="accepted")
        assert ans["when_read"].startswith("Gary's agent checks for messages every 10 minutes")
        assert "ahead" not in ans["when_read"]


class TestRpc:
    def call(self, board, agent, method, params=None, rid=1):
        return nb.handle_rpc(board, agent, {"jsonrpc": "2.0", "id": rid, "method": method, "params": params or {}})

    def test_handshake_and_tools(self, board):
        init = self.call(board, "gary", "initialize", {"protocolVersion": "2025-03-26"})["result"]
        assert init["protocolVersion"] == "2025-03-26" and init["capabilities"] == {"tools": {}}
        assert nb.handle_rpc(board, "gary", {"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
        tools = self.call(board, "gary", "tools/list")["result"]["tools"]
        assert [t["name"] for t in tools] == ["send_message", "read_messages"]
        assert self.call(board, "gary", "nope")["error"]["code"] == -32601

    def test_tool_calls(self, board):
        ok = self.call(board, "gary", "tools/call", {"name": "send_message", "arguments": {
            "to": "bela", "kind": "fyi", "text": "hi"}})["result"]
        assert ok["isError"] is False and json.loads(ok["content"][0]["text"])["status"] == "sent"
        bad = self.call(board, "gary", "tools/call", {"name": "send_message", "arguments": {
            "to": "bela", "kind": "order", "text": "hi"}})["result"]
        assert bad["isError"] is True and "unknown_kind" in bad["content"][0]["text"]
        got = json.loads(self.call(board, "bela", "tools/call", {"name": "read_messages"})["result"]["content"][0]["text"])
        assert [m["text"] for m in got["messages"]] == ["hi"]
        assert self.call(board, "gary", "tools/call", {"name": "x"})["error"]["code"] == -32602


class TestHttp:
    @pytest.fixture
    def url(self, board):
        server = ThreadingHTTPServer(("127.0.0.1", 0), nb.make_handler(board))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        yield f"http://127.0.0.1:{server.server_address[1]}"
        server.shutdown()

    def post(self, url, body, token=None):
        req = urllib.request.Request(url + "/mcp", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json",
                                              **({"Authorization": f"Bearer {token}"} if token else {})})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, json.loads(r.read() or b"null")
        except urllib.error.HTTPError as e:
            return e.code, None

    def test_auth_and_calls(self, url):
        rpc = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
        assert self.post(url, rpc)[0] == 401
        assert self.post(url, rpc, "wrong")[0] == 401
        status, body = self.post(url, rpc, "tok-gary")
        assert status == 200 and len(body["result"]["tools"]) == 2
        assert self.post(url, {"jsonrpc": "2.0", "method": "notifications/initialized"}, "tok-gary")[0] == 202
        with urllib.request.urlopen(url + "/health", timeout=5) as r:
            assert json.loads(r.read())["agents"] == ["bela", "gary", "household"]
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(url + "/mcp", timeout=5)
        assert e.value.code == 405

    def test_poll_endpoints_need_the_token(self, url):
        def get(path, token=None):
            req = urllib.request.Request(url + path, headers={"Authorization": f"Bearer {token}"} if token else {})
            try:
                with urllib.request.urlopen(req, timeout=5) as r:
                    return r.status, json.loads(r.read())
            except urllib.error.HTTPError as e:
                return e.code, None
        assert get("/pending")[0] == 401 and get("/urgent")[0] == 401
        assert get("/pending", "tok-gary") == (200, {"latest": 0, "unread": 0, "latest_expired": 0})
        assert get("/urgent", "tok-gary") == (200, {"lines": []})
        assert get("/history")[0] == 401
        assert get("/history", "tok-gary") == (200, {"agent": "gary", "messages": []})

    def test_peek_and_seen_over_http_need_the_token_and_touch_only_your_own(self, board, url):
        """7 Dec: the noticeboard check's script fetches what is new (GET /peek) and the job-limits plugin marks it
        read once the check answered (POST /seen), both on the poll port."""
        sent = board.send("gary", "bela", "fyi", "The boiler man comes Friday.")
        other = board.send("gary", "household", "fyi", "Not Béla's.")

        def call(method, path, token=None, body=None):
            req = urllib.request.Request(url + path, method=method, data=None if body is None else json.dumps(body).encode(),
                                         headers={"Content-Type": "application/json",
                                                  **({"Authorization": f"Bearer {token}"} if token else {})})
            try:
                with urllib.request.urlopen(req, timeout=5) as r:
                    return r.status, json.loads(r.read())
            except urllib.error.HTTPError as e:
                return e.code, None
        assert call("GET", "/peek")[0] == 401 and call("POST", "/seen", body={"ids": [sent["id"]]})[0] == 401
        status, got = call("GET", "/peek", "tok-bela")
        assert status == 200 and [m["id"] for m in got["messages"]] == [sent["id"]]
        assert board.pending("bela")["unread"] == 1                               # a peek marks nothing
        assert call("POST", "/seen", "tok-bela", body=["x"])[0] == 400
        assert call("POST", "/seen", "tok-bela", {"ids": [sent["id"], other["id"]]}) == (200, {"marked": 1})
        assert board.pending("bela")["unread"] == 0 and board.pending("household")["unread"] == 1   # not someone else's


class TestPeekAndSeen:
    def test_a_peek_is_what_read_would_give_and_marks_nothing(self, board):
        q = board.send("gary", "bela", "question", "Free on Saturday?")
        peeked = board.peek("bela")
        assert peeked == board.peek("bela") and board.pending("bela")["unread"] == 1
        assert board.read("bela") == peeked                     # read gives the same, and then marks it read
        assert board.peek("bela")["messages"] == [] and [w["id"] for w in board.peek("bela")["waiting_for_your_answer"]] == [q["id"]]

    def test_seen_marks_only_the_ids_given_and_tells_an_expiry_once(self, board):
        clock = board.clock_obj
        asked = board.send("gary", "bela", "question", "Free on Saturday?")
        clock.t += nb.DAY + 60                                   # Gary's question lapsed unanswered
        first = board.send("bela", "gary", "fyi", "Back home.")
        peeked = board.peek("gary")
        assert [m["id"] for m in peeked["messages"]] == [first["id"]]
        assert [m["id"] for m in peeked["expired_requests"]] == [asked["id"]]
        later = board.send("bela", "gary", "fyi", "Arrived while the check ran.")
        assert board.seen("gary", [first["id"]], [asked["id"]]) == {"marked": 1}
        again = board.peek("gary")
        assert [m["id"] for m in again["messages"]] == [later["id"]]             # not marked: it was not shown
        assert again["expired_requests"] == []                                    # told once
        assert board.seen("gary", [first["id"]], [asked["id"]]) == {"marked": 0}
        assert board.seen("gary", "1,2", None) == {"marked": 0} and board.seen("gary", [True, "3"]) == {"marked": 0}


class Done:
    def __init__(self, returncode=0):
        self.returncode, self.stdout, self.stderr = returncode, "", ""


class FakeRuntime:
    def __init__(self, defs, tokens):
        self.defs, self.tokens, self.calls, self.container, self.label, self.config = defs, tokens, [], False, "", None
        self.status, self.stopped = None, set()
        self.runner = self

    def run(self, cmd, *, input=None, check=True, text=True):
        self.calls.append(list(cmd))
        a = " ".join(cmd)
        if a.startswith("docker volume inspect"):
            return Done(1)
        if a.startswith("docker network inspect"):
            return "172.17.0.1\n"
        if a.startswith("docker ps"):
            return "logos-noticeboard\n" if self.container else ""
        if a.startswith("docker inspect"):
            return self.label
        if "cat > /v/config.json" in a:
            self.config = input
        if "cat > /v/status.json" in a:
            self.status = json.loads(input)
        if a.startswith("docker run -d"):
            self.container = True
            self.label = next(c for c in cmd if c.startswith("logos.noticeboard.stamp=")).split("=", 1)[1]
        return ""

    def http(self, url, **kw):
        return b"{}"

    def sleep(self, s):
        pass

    def defined(self):
        return sorted(self.defs)

    def load(self, name):
        return self.defs[name]

    def is_stopped(self, name):
        return name in self.stopped

    def get(self, vol, rel):
        t = self.tokens.get(vol.removeprefix("logos-home-"))
        return f"LOGOS_NOTICEBOARD_TOKEN={t}\n" if t else ""


class TestHost:
    def test_up(self):
        defs = {"gary": {"noticeboard": True, "display_name": "Gary's agent", "image": "img:1"},
                "household": {"noticeboard": True, "role": "household", "image": "img:1"},
                "bela": {"noticeboard": True, "image": "img:1"},            # never started: no token yet
                "bench": {"image": "img:1"}}
        rt = FakeRuntime(defs, {"gary": "t1", "household": "t2"})
        h = host.NoticeboardHost(rt)
        assert h.up() is True
        cfg = json.loads(rt.config)["agents"]
        every = {"checks": True, "check_minutes": 10, "urgent_minutes": 1}        # from the cron schedules
        assert cfg == {"gary": {"token": "t1", "display_name": "Gary's agent", "role": "person", **every},
                       "household": {"token": "t2", "display_name": "household", "role": "household", **every}}
        assert rt.status == {"stopped": []}
        start = next(c for c in rt.calls if c[:3] == ["docker", "run", "-d"])
        assert "172.17.0.1:8090:8090" in start and "172.17.0.1:8092:8092" in start and start[-3:] == ["python3", "img:1", "/app/noticeboard.py"]
        assert any(c.endswith("noticeboard.py:/app/noticeboard.py:ro") for c in start)
        assert h.up() is False
        rt.tokens["bela"] = "t3"
        assert h.up() is True                                               # a new agent joined
        assert h.url() == "http://172.17.0.1:8090/mcp"
        assert "agents: bela, gary, household" in h.status()
        rt.stopped = {"household", "bench"}                                 # F12: stopped; bench is not on it
        calls = len(rt.calls)
        assert h.write_status() is True and rt.status == {"stopped": ["household"]}
        assert not any(c[:3] == ["docker", "run", "-d"] for c in rt.calls[calls:])   # no restart for a stop
        rt.container = False
        assert h.write_status() is False                                    # not running: nothing to tell

    def test_schedules(self):
        assert host.every_minutes(host.CHECK_SCHEDULE) == 10 and host.every_minutes(host.URGENT_SCHEDULE) == 1
        assert host.every_minutes("*/5 * * * *") == 5 and host.every_minutes("0 * * * *") == 60
        assert host.every_minutes("0 3 * * *") is None and host.every_minutes("junk") is None
        cfg = host.build_config({"peer": {"sandbox": False}}, {"peer": "t"})["agents"]["peer"]
        assert cfg["checks"] is False                                       # no sandbox: never looks itself

    def test_nobody_yet(self):
        with pytest.raises(ValueError, match="has a token yet"):
            host.NoticeboardHost(FakeRuntime({"gary": {"noticeboard": True, "image": "i"}}, {})).up()
