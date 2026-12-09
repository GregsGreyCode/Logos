"""What an agent is doing, for the chat's "… is thinking" line (9 Dec): the guard notes the NAME of the tool a turn
in progress last called (from the model's reply and from the agent's next request), and one agent's own queue view
says it in words. Never a tool's arguments, never what it found, never another agent's."""
import http.client
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from gateway import dashboard_api, model_guard, model_server, run_timeline

SYSTEM = {"role": "system", "content": "In Logos you are called **Alex**.\nBe kind."}
SECRET = "dentist with sam on friday"


def call(name, args="{}"):
    return {"id": "c1", "type": "function", "function": {"name": name, "arguments": args}}


def body(*after, **more):
    return json.dumps({"model": "m", "stream": True, "messages": [SYSTEM, {"role": "user", "content": "hello"}, *after], **more}).encode()


def test_the_tool_a_request_brings_the_result_of():
    asked = {"role": "assistant", "content": "", "tool_calls": [call("read_file"), call("mcp__calendar__list_events", json.dumps({"q": SECRET}))]}
    result = {"role": "tool", "tool_call_id": "c1", "content": SECRET}
    assert model_guard.tool_of(body()) == ""                                  # a new message: no tool yet
    assert model_guard.tool_of(body(asked, result, result)) == "mcp__calendar__list_events"    # the last one called
    assert model_guard.tool_of(body(asked, result, {"role": "user", "content": "and then?"})) == ""
    assert model_guard.tool_of(body(asked)) == "" and model_guard.tool_of(b"not json") == "" and model_guard.tool_of(b"[]") == ""
    odd = {"role": "assistant", "tool_calls": [call("a name with spaces " + SECRET)]}
    assert model_guard.tool_of(body(odd, result)) == ""                        # only what can be a tool's name
    assert model_guard.tool_of(body({"role": "assistant", "tool_calls": "x"}, result)) == ""


def test_the_tool_a_reply_calls_and_never_words_that_look_like_one():
    piece = b'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"c","type":"function","function":{"name":"mcp__mail__mail_new","arguments":""}}]}}]}\n\n'
    assert model_guard.called_in(piece) == "mcp__mail__mail_new"
    said = json.dumps({"choices": [{"delta": {"content": 'I would send {"function": {"name": "terminal"}}'}}]}).encode()
    assert model_guard.called_in(said) == "" and model_guard.called_in(b"") == ""
    assert model_guard.tools_view({"Alex": {"tool": "memory", "at": 100.0}, "Sam": {"tool": "patch", "at": 0.0}},
                                  100.0 + model_guard.TOOL_MEMORY) == {"Alex": "memory"}     # a turn that died is forgotten


class Model(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    replies = []          # each: the pieces of one streamed reply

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


def test_the_guard_follows_a_turn_from_tool_to_tool_and_forgets_it_at_the_answer():
    up = serve(Model)
    g = serve(model_guard.make_handler(f"http://127.0.0.1:{up.server_address[1]}", connect_timeout=1))
    port = g.server_address[1]

    def ask(sent, reply):
        Model.replies.append(reply)
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        c.request("POST", "/v1/chat/completions", body=sent, headers={"Content-Type": "application/json"})
        return c.getresponse().read()

    def tools():
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        c.request("GET", "/guard/health")
        h = c.getresponse().read()
        assert SECRET.encode() not in h
        return json.loads(h)["tools"]

    words = lambda text: b'data: ' + json.dumps({"choices": [{"delta": {"content": text}}]}).encode() + b'\n\n'
    whole = b'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"c","type":"function","function":{"name":"mcp__logos_web__search_web","arguments":"{\\"q\\": \\"' + SECRET.encode() + b'\\"}"}}]}}]}\n\n'
    try:
        assert tools() == {}
        # the model calls a tool, its name cut in two by a chunk's end: known from that moment, while the tool runs
        ask(body(), [words("hm"), whole[:95], whole[95:]])
        assert tools() == {"Alex": "mcp__logos_web__search_web"}
        # the next request brings its result and the model answers: the turn is over, nothing is kept
        asked = {"role": "assistant", "tool_calls": [call("mcp__logos_web__search_web")]}
        ask(body(asked, {"role": "tool", "tool_call_id": "c", "content": SECRET}), [words("Here it is.")])
        assert tools() == {}
        # a guard that started mid-turn learns the tool from the request alone, until that request is answered
        Model.replies.append([words("one"), words("two")])
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        c.request("POST", "/v1/chat/completions", body=body({"role": "assistant", "tool_calls": [call("memory")]}, {"role": "tool", "content": "x"}),
                  headers={"Content-Type": "application/json"})
        r = c.getresponse(); r.read(10)
        assert tools() == {"Alex": "memory"}
        r.read()
        for _ in range(40):
            if tools() == {}:
                break
            time.sleep(0.05)
        assert tools() == {}
        # a scheduled job's tools, and a request that names no agent, are no part of a chat's line
        ask(json.dumps({"model": "m", "stream": True, "messages": [{"role": "user", "content": "hi"}]}).encode(), [whole])
        job = json.loads(body()); job["messages"][0]["content"] += "\n" + model_guard.CRON_MARK.decode()
        ask(json.dumps(job).encode(), [whole])
        assert tools() == {}
        # a new message forgets what the turn before was at (one that was stopped half-way, say)
        ask(body(), [whole])
        assert tools() == {"Alex": "mcp__logos_web__search_web"}
        ask(body(), [words("Hello.")])
        assert tools() == {}
    finally:
        g.shutdown(); up.shutdown()


def test_in_words_by_kind_and_nothing_rather_than_a_raw_name():
    w = run_timeline.doing_words
    assert w("mcp__calendar__list_events") == w("mcp_calendar_find_free_time") == "checking the calendar"
    assert w("mcp__calendar__add_event") == "updating the calendar"
    assert w("mcp__mail__mail_new") == "reading email" and w("mcp__mail__mail_search") == "searching email"
    assert w("mcp__logos_web__search_web") == w("mcp__web__search_web") == w("web_search") == "searching the web"
    assert w("mcp__logos_web__read_page") == w("web_extract") == "reading a page"
    assert w("mcp__noticeboard__read_messages") == "checking the noticeboard"
    assert w("mcp__house__tick_items") == "checking the lists" and w("mcp__house__set_lights") == "checking the house"
    assert w("memory") == "checking its memory" and w("vault_search") == "searching its notes"
    assert w("cronjob_manage") == "looking at routines" and w("terminal") == "running a command" and w("read_file") == "reading a file"
    for unknown in ("", None, "mcp__newthing__do_it", "something_else", "clarify", "send_message", "x" * 500):
        assert w(unknown) == ""
    kinds = set(run_timeline.TOOL_WORDS.values()) | set(run_timeline.TOOL_PREFIXES.values())
    assert set(run_timeline.DOING_KINDS) <= kinds                              # one list of kinds, not two
    assert all(len(v) <= 32 and v == v.strip() for v in [*run_timeline.DOING_KINDS.values(), *run_timeline.DOING_TOOLS.values()])


def test_only_an_agents_own_view_says_what_it_is_doing():
    health = {"queue": {"slots": 1, "line": []}, "doing": [{"id": 7, "who": "person", "agent": "Alex", "seconds": 20, "phase": "thinking"}],
              "recent": [], "tools": {"Alex": "mcp__calendar__list_events", "Sam": "mcp__mail__mail_new", "Gary": {"not": "a name"}}}
    http_ = lambda url, timeout=10, **k: json.dumps(health).encode()
    assert "tools" not in model_server.queue_now(http_, "u", names=True, stop=True)       # the Models page: never
    assert "tools" not in model_server.queue_now(http_, "u")
    q = {"known": True, **model_server.queue_now(http_, "u", names=True, tools=True)}
    assert q["tools"] == {"Alex": "mcp__calendar__list_events", "Sam": "mcp__mail__mail_new"}
    mine = dashboard_api.queue_of_agent(q, {"alex", "Alex"})
    assert mine["tool"] == "checking the calendar" and "tools" not in mine
    assert "mail" not in json.dumps(mine) and "Sam" not in json.dumps(mine) and "mcp" not in json.dumps(mine)
    assert "tool" not in dashboard_api.queue_of_agent(q, {"gary", "Gary"})
    q["tools"] = {"Alex": "mcp__newthing__do_it"}
    assert "tool" not in dashboard_api.queue_of_agent(q, {"alex", "Alex"})                # unknown: nothing, not its name
    old = {"known": True, **model_server.queue_now(lambda url, timeout=10, **k: json.dumps({**health, "tools": None}).encode(), "u", names=True, tools=True)}
    assert "tool" not in dashboard_api.queue_of_agent(old, {"alex", "Alex"})              # a guard from before
