"""The chat's "Debug details" (10 Dec): the guard numbers an agent's model requests turn by turn, and one agent's own
queue view says them in numbers: the request in progress, and each finished turn in one line. Counts, sizes, times
and tool names; never what was said, never another agent's."""
import http.client
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from gateway import dashboard_api, model_guard, model_server

SYSTEM = {"role": "system", "content": "In Logos you are called **Alex**.\nBe kind."}
SECRET = "dentist with sam on friday"


def call(name):
    return {"id": "c1", "type": "function", "function": {"name": name, "arguments": json.dumps({"q": SECRET})}}


def body(*after, said="hello", **more):
    return json.dumps({"model": "m", "stream": True, "messages": [SYSTEM, {"role": "user", "content": said}, *after], **more}).encode()


ASKED = {"role": "assistant", "content": "", "tool_calls": [call("search_web")]}
RESULT = {"role": "tool", "tool_call_id": "c1", "content": SECRET}


def test_what_tells_one_new_message_from_another():
    first = model_guard.turn_mark(body(said=SECRET))
    assert first and SECRET not in first and first == model_guard.turn_mark(body(said=SECRET, stream=False))   # sent again
    assert model_guard.turn_mark(body(said="other")) != first
    # the same words later in the conversation are another message
    assert model_guard.turn_mark(body(ASKED, RESULT, {"role": "user", "content": SECRET}, said=SECRET)) != first
    assert model_guard.turn_mark(body(ASKED, RESULT)) == ""                   # a tool's result: a step, not a message
    assert model_guard.turn_mark(b"not json") == "" and model_guard.turn_mark(b"[]") == "" and model_guard.turn_mark(b'{"messages": []}') == ""


def test_a_turns_requests_are_counted_from_its_message():
    turns = {}
    assert model_guard.turn_step(turns, "Alex", "", 1000.0, 1.0) is None      # a step of a turn never seen to start
    assert turns == {}
    assert model_guard.turn_step(turns, "Alex", "2:aa", 1000.0, 1.0) == (1000.0, 1)
    assert model_guard.turn_step(turns, "Alex", "", 1010.0, 11.0) == (1000.0, 2)
    assert model_guard.turn_step(turns, "Alex", "2:aa", 1015.0, 16.0) == (1000.0, 3)    # the same request sent again
    assert model_guard.turn_step(turns, "Sam", "2:aa", 1016.0, 17.0) == (1016.0, 1)     # each agent its own
    assert model_guard.turn_step(turns, "Alex", "", 1020.0, 21.0) == (1000.0, 4)
    assert model_guard.turns_view(turns, 30.0) == {"Alex": {"started": 1000.0, "requests": 4}, "Sam": {"started": 1016.0, "requests": 1}}
    assert model_guard.turn_step(turns, "Alex", "4:bb", 1100.0, 101.0) == (1100.0, 1)   # a new message: a new turn
    assert model_guard.turns_view(turns, 17.0 + model_guard.TOOL_MEMORY + 1) == {"Alex": {"started": 1100.0, "requests": 1}}


def test_what_a_finished_request_keeps_for_its_turn():
    assert model_guard.recent_turn(None, {"tools_back": ["a"], "calls": True}) == {}
    assert model_guard.recent_turn((1000.0, 2), {"tools_back": ["a", "b"], "calls": True, "seconds": 3}) == {
        "turn": 1000.0, "step": 2, "tools_back": ["a", "b"], "calls": True}
    assert model_guard.recent_turn((1000.0, 3), {"status": 200}) == {"turn": 1000.0, "step": 3}
    assert model_guard.recent_turn((1000.0, None), {}) == {"turn": 1000.0}    # a sub-agent's: with the turn, uncounted


class Model(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    replies = []

    def log_message(self, *a):
        pass

    def do_GET(self):
        self.send_response(200); self.send_header("Content-Length", "2"); self.end_headers(); self.wfile.write(b"{}")

    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream"); self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        for data in Model.replies.pop(0):
            self.wfile.write(b"%x\r\n%s\r\n" % (len(data), data)); self.wfile.flush()
            time.sleep(0.02)
        self.wfile.write(b"0\r\n\r\n")


def serve(handler):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def test_the_guard_numbers_a_turn_and_keeps_it_with_each_finished_request(tmp_path):
    up = serve(Model)
    g = serve(model_guard.make_handler(f"http://127.0.0.1:{up.server_address[1]}", connect_timeout=1, state_dir=str(tmp_path)))
    port = g.server_address[1]

    def ask(sent, reply):
        Model.replies.append(reply)
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        c.request("POST", "/v1/chat/completions", body=sent, headers={"Content-Type": "application/json"})
        return c.getresponse().read()

    def health():
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        c.request("GET", "/guard/health")
        h = c.getresponse().read()
        assert SECRET.encode() not in h
        return json.loads(h)

    def settled(n):
        for _ in range(60):
            h = health()
            if len(h["recent"]) == n:
                return h
            time.sleep(0.05)
        raise AssertionError(health())

    words = lambda text: b'data: ' + json.dumps({"choices": [{"delta": {"content": text}}]}).encode() + b'\n\n'
    calls = b'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"c1","type":"function","function":{"name":"search_web","arguments":"{}"}}]}}]}\n\n'
    usage = b'data: {"choices":[],"usage":{"prompt_tokens":1200,"completion_tokens":30}}\n\n'
    try:
        assert health()["turns"] == {}
        before = time.time()
        ask(body(), [calls, usage])                                           # the message: the model asks for a tool
        h = settled(1)
        started = h["turns"]["Alex"]["started"]
        assert h["turns"] == {"Alex": {"started": started, "requests": 1}} and before - 1 <= started <= time.time()
        ask(body(ASKED, RESULT), [words("Here it is."), usage])               # the tool's result: the answer
        h = settled(2)
        assert h["turns"]["Alex"] == {"started": started, "requests": 2}
        one, two = h["recent"]
        assert (one["turn"], one["step"], one["calls"]) == (started, 1, True) and "tools_back" not in one
        assert (two["turn"], two["step"], two["tools_back"]) == (started, 2, ["search_web"]) and "calls" not in two
        assert two["prompt_tokens"] == 1200 and two["completion_tokens"] == 30
        # a scheduled job, and a request that names no agent, are no part of anyone's turn
        job = json.loads(body()); job["messages"][0]["content"] += "\n" + model_guard.CRON_MARK.decode()
        ask(json.dumps(job).encode(), [words("Done.")])
        ask(json.dumps({"model": "m", "stream": True, "messages": [{"role": "user", "content": "hi"}]}).encode(), [words("Hi.")])
        h = settled(4)
        assert all("turn" not in r and "step" not in r for r in h["recent"][2:]) and h["turns"]["Alex"]["requests"] == 2
        # a sub-agent's request goes with its parent's turn, uncounted
        sub = json.dumps({"model": "m", "stream": True, "user": "logos-sub:Alex", "messages": [{"role": "user", "content": "look"}]}).encode()
        ask(sub, [words("Found.")])
        h = settled(5)
        assert h["recent"][4]["turn"] == started and "step" not in h["recent"][4] and h["turns"]["Alex"]["requests"] == 2
        # the next message starts the next turn at 1
        ask(body(ASKED, RESULT, {"role": "assistant", "content": "Here it is."}, {"role": "user", "content": "and then?"}), [words("Then this.")])
        h = settled(6)
        assert h["turns"]["Alex"]["requests"] == 1 and h["turns"]["Alex"]["started"] > started and h["recent"][5]["step"] == 1
        # what is kept over a restart has the turn too, and nothing that was said
        # (the file is written just after the row shows in health: wait for it, as settled() does for the rows)
        for _ in range(60):
            if len(model_guard.load_recent(str(tmp_path))) == 6:
                break
            time.sleep(0.05)
        kept = (tmp_path / model_guard.RECENT_FILE).read_text()
        assert SECRET not in kept
        assert [r.get("step") for r in model_guard.load_recent(str(tmp_path))] == [1, 2, None, None, None, 1]
        # the summary the chat shows, from these very rows
        t2, t1 = model_server.turn_summaries([r for r in h["recent"] if r.get("agent") == "Alex"])
        assert (t1["requests"], t1["tools"]) == (3, [{"name": "search_web", "n": 1}])
        assert "prompt_tokens" not in t1                                      # the sub-agent's reply reported none: no sum
        assert t2["requests"] == 1 and t2["tools"] == []
    finally:
        g.shutdown(); up.shutdown()


def row(turn, step, ended, **kw):
    return {"agent": "Alex", "who": "person", "turn": turn, "step": step, "ended": ended, "seconds": 10.0, "first_s": 4.0,
            "waited_s": 0.0, "prompt_tokens": 20000, "completion_tokens": 60, "status": 200, **kw}


def test_a_finished_turn_in_one_line_of_numbers():
    rows = [row(1000.0, 1, 1012.0, calls=True), row(1000.0, 2, 1030.0, calls=True, tools_back=["search_web", "read_page"]),
            row(1000.0, 3, 1041.5, tools_back=["search_web"], completion_tokens=180, seconds=16.0)]
    (t,) = model_server.turn_summaries(rows)
    assert t == {"started": 1000.0, "ended": 1041.5, "seconds": 41.5, "requests": 3, "prompt_tokens": 60000, "completion_tokens": 300,
                 "tok_s": 12.5,                                                # 300 tokens over 6 + 6 + 12 s of writing
                 "tools": [{"name": "search_web", "n": 2}, {"name": "read_page", "n": 1}]}


def test_nothing_rather_than_a_guess():
    whole = [row(1000.0, 1, 1012.0, calls=True), row(1000.0, 2, 1030.0)]
    assert len(model_server.turn_summaries(whole)) == 1
    assert model_server.turn_summaries(whole[1:]) == []                       # its first request is no longer kept
    assert model_server.turn_summaries(whole[:1]) == []                       # still going: its last reply asks for a tool
    assert model_server.turn_summaries([row(1000.0, 1, 1012.0, calls=True), row(1000.0, 3, 1030.0)]) == []     # one missing
    old = [{"agent": "Alex", "who": "person", "ended": 1012.0, "seconds": 10.0}]          # a guard from before: no turn
    assert model_server.turn_summaries(old) == [] and model_server.turn_summaries([None, {}, {"turn": "x", "ended": 1}]) == []
    # tokens the model server did not report for every request are not summed; no speed without a time to go by
    (t,) = model_server.turn_summaries([row(1000.0, 1, 1012.0, calls=True, prompt_tokens=None), row(1000.0, 2, 1030.0, first_s=None, completion_tokens=None)])
    assert "prompt_tokens" not in t and "completion_tokens" not in t and t["tok_s"] == 10.0     # of the one request that says
    (t,) = model_server.turn_summaries([row(1000.0, 1, 1012.0, first_s=None)])
    assert "tok_s" not in t and t["completion_tokens"] == 60
    (t,) = model_server.turn_summaries([row(1000.0, 1, 1012.0, status="stopped", prompt_tokens=None, completion_tokens=None)])
    assert t["status"] == "stopped"
    many = [row(1000.0 + 100 * i, 1, 1010.0 + 100 * i) for i in range(model_server.DEBUG_TURNS + 5)]
    got = model_server.turn_summaries(many)
    assert len(got) == model_server.DEBUG_TURNS and got[0]["started"] > got[-1]["started"]      # newest first


HEALTH = {"queue": {"slots": 1, "window": 101376, "line": [{"id": 9, "who": "person", "agent": "Sam", "seconds": 3, "est_tokens": 9000}]},
          "doing": [{"id": 7, "who": "person", "agent": "Alex", "seconds": 20, "phase": "thinking", "est_tokens": 25400, "waited_s": 4.0}],
          "tools": {"Alex": "mcp__calendar__list_events", "Sam": "terminal"},
          "turns": {"Alex": {"started": 2000.0, "requests": 3}, "Sam": {"started": 2100.0, "requests": 1}},
          "recent": [row(1000.0, 1, 1012.0), {**row(1500.0, 1, 1512.0, tools_back=["terminal"]), "agent": "Sam"}]}


def view(health=HEALTH, **kw):
    return {"known": True, **model_server.queue_now(lambda url, timeout=10, **k: json.dumps(health).encode(), "u", names=True, tools=True, **kw)}


def test_only_asked_for_and_only_an_agents_own():
    assert "debug" not in view() and "debug" not in dashboard_api.queue_of_agent(view(), {"alex", "Alex"}, True)
    assert "debug" not in dashboard_api.queue_of_agent(view(debug=True), {"alex", "Alex"})
    mine = dashboard_api.queue_of_agent(view(debug=True), {"alex", "Alex"}, True)
    assert mine["debug"]["now"] == {"window": 101376, "tool": "mcp__calendar__list_events", "requests": 3, "who": "person", "seconds": 20,
                                    "est_tokens": 25400, "state": "thinking", "waited_s": 4.0}
    assert [t["started"] for t in mine["debug"]["turns"]] == [1000.0]
    assert "Sam" not in json.dumps(mine) and "terminal" not in json.dumps(mine) and "rows" not in mine["debug"]
    theirs = dashboard_api.queue_of_agent(view(debug=True), {"sam", "Sam"}, True)
    assert theirs["debug"]["now"] == {"window": 101376, "tool": "terminal", "requests": 1, "who": "person", "seconds": 3, "est_tokens": 9000,
                                      "state": "waiting", "ahead": 1}
    assert "Alex" not in json.dumps(theirs) and "calendar" not in json.dumps(theirs)
    nobody = dashboard_api.queue_of_agent(view(debug=True), {"robin", "Robin"}, True)
    assert nobody["debug"] == {"now": None, "turns": []}


def test_between_requests_and_a_guard_from_before():
    idle = {**HEALTH, "doing": [], "queue": {**HEALTH["queue"], "line": []}}
    got = dashboard_api.queue_of_agent(view(idle, debug=True), {"Alex"}, True)["debug"]["now"]
    assert got == {"window": 101376, "tool": "mcp__calendar__list_events", "requests": 3, "state": "tool"}     # the tool runs
    done = {**idle, "tools": {}}
    assert dashboard_api.queue_of_agent(view(done, debug=True), {"Alex"}, True)["debug"]["now"] is None        # nothing in progress
    old = {"queue": {"slots": 1, "line": []}, "doing": HEALTH["doing"], "recent": [{"agent": "Alex", "who": "person", "ended": 5.0, "seconds": 2.0}]}
    got = dashboard_api.queue_of_agent(view(old, debug=True), {"Alex"}, True)["debug"]
    assert got["turns"] == [] and got["now"]["requests"] == 0 and got["now"]["window"] == 0 and got["now"]["state"] == "thinking"
    assert dashboard_api.queue_of_agent({"known": False}, {"Alex"}, True) == {"known": False}


def test_the_switch_is_a_persons_own_option_off_unless_chosen():
    assert dashboard_api._pref_ok("debug", True) and dashboard_api._pref_ok("debug", False)
    assert not dashboard_api._pref_ok("debug", "on") and not dashboard_api._pref_ok("debug", None)
