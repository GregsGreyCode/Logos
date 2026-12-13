"""gateway/model_guard.py and the nightly model test (11 Dec): the test's requests go after the household's, give way
to them, are dropped when their caller hangs up, and are all cleared with one call. Made-up servers only."""
import http.client
import json
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from gateway import model_gateway, model_guard
from gateway.model_guard import PERSON, SCHEDULED, SPEAKER, TEST, Gate

BENCH = "Benchmark agent"


def named(name, text="hello", **more):
    return {"model": "example/model-a", "stream": True, **more,
            "messages": [{"role": "system", "content": f"In Logos you are called **{name}**: in the chat."},
                         {"role": "user", "content": text}]}


class Upstream(BaseHTTPRequestHandler):
    """A model server that answers in three pieces; ``hold`` keeps the rest back after the first; ``silent`` keeps
    even the first back (a model reading a long prompt)."""
    protocol_version = "HTTP/1.1"
    seen = []
    hold = None
    silent = None

    def log_message(self, *a):
        pass

    def do_GET(self):
        body = json.dumps({"data": []}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        sent = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        Upstream.seen.append((self.path, sent))
        if Upstream.silent is not None:
            Upstream.silent.wait(8)
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            for word in ("one", "two", "three"):
                data = f"data: {word}\n\n".encode()
                self.wfile.write(b"%x\r\n%s\r\n" % (len(data), data))
                self.wfile.flush()
                if word == "one" and Upstream.hold is not None:
                    Upstream.hold.wait(8)
            self.wfile.write(b"0\r\n\r\n")
        except OSError:
            Upstream.seen.append(("closed", sent))


def serve(handler):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


@pytest.fixture
def guard():
    Upstream.seen, Upstream.hold, Upstream.silent = [], None, None
    up = serve(Upstream)
    g = serve(model_guard.make_handler(f"http://127.0.0.1:{up.server_address[1]}", connect_timeout=1, log=lambda *a, **k: None,
                                       test_agents=[BENCH], test_yield=0.3))
    yield g.server_address[1]
    for ev in (Upstream.hold, Upstream.silent):
        if ev is not None:
            ev.set()
    Upstream.hold = Upstream.silent = None
    g.shutdown(); up.shutdown()


def ask(port, body, path="/v1/chat/completions"):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=8)
    c.request("POST", path, body=json.dumps(body), headers={"Content-Type": "application/json"})
    return c


def call(port, method="GET", path="/guard/health", body=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    c.request(method, path, body=json.dumps(body) if body is not None else None)
    r = c.getresponse()
    return r.status, json.loads(r.read())


def until(fn, tries=80):
    for _ in range(tries):
        got = fn()
        if got:
            return got
        time.sleep(0.05)
    return fn()


# ── the line ─────────────────────────────────────────────────────────────────────────────────

def order_served(gate, arrivals):
    first, _, _ = gate.enter(10)
    order, threads = [], []

    def go(prio, name):
        t = gate.enter(10, prio)[0]
        order.append(name)
        gate.leave(t)
    for prio, name in arrivals:
        threads.append(threading.Thread(target=go, args=(prio, name), daemon=True))
        threads[-1].start()
        time.sleep(0.08)
    gate.leave(first)
    for t in threads:
        t.join(3)
    return order


def test_the_models_test_goes_after_everything_of_the_households():
    gate = Gate(1, lambda: 0)
    got = order_served(gate, [(TEST, "test 1"), (TEST, "test 2"), (SCHEDULED, "a job"), (PERSON, "a message"), (SPEAKER, "speaker")])
    assert got == ["speaker", "a message", "a job", "test 1", "test 2"]


def test_waiting_never_moves_a_test_request_up_and_it_is_never_sent_in_beside_another():
    now = [0.0]
    gate = Gate(1, lambda: 0, clock=lambda: now[0], age_bump=300, max_wait=300)
    gate.room = 4                                    # the server has room: a household request would go in alongside
    old_test, new_job = (TEST, 1, 10, 0.0, "", ""), (SCHEDULED, 2, 10, 9000.0, "", "")
    now[0] = 9001.0                                  # the test request has waited two and a half hours
    assert gate._rank(old_test, now[0]) > gate._rank(new_job, now[0])
    assert gate._rank((SCHEDULED, 3, 10, 0.0, "", ""), now[0])[0] == PERSON      # a job that waited did move up
    assert gate.view()["test_waiting"] == 0


def test_a_running_test_request_gives_way_once_a_household_request_has_waited_the_bound():
    now, cut = [0.0], []
    gate = Gate(1, lambda: 0, clock=lambda: now[0], test_yield=90, on_yield=lambda tickets: cut.append(list(tickets)) or tickets)
    ticket = gate.enter(10, TEST)[0]
    with gate.cond:
        assert gate._give_way(PERSON, 10.0) == 80.0 and cut == []          # not yet: due in 80 s
        assert gate._give_way(TEST, 500.0) is None and cut == []           # another test request never cuts one
        assert gate._give_way(SPEAKER, 0.0) is None and cut == [[ticket]]  # someone at the speaker: at once
        assert gate._give_way(PERSON, 200.0) is None and cut == [[ticket]]  # told once
    gate.leave(ticket)
    household = gate.enter(10, PERSON)[0]
    with gate.cond:
        assert gate._give_way(SCHEDULED, 500.0) is None and cut == [[ticket]]   # a household request is never cut
    gate.leave(household)


def test_a_waiting_request_whose_caller_hung_up_leaves_the_line():
    gate = Gate(1, lambda: 0)
    first = gate.enter(10)[0]
    alive, out = [True], []

    def go():
        try:
            gate.enter(10, TEST, alive=lambda: alive[0])
            out.append("served")
        except model_guard.Gone:
            out.append("gone")
    t = threading.Thread(target=go, daemon=True)
    t.start()
    until(lambda: gate.view()["waiting"] == 1)
    alive[0] = False
    with gate.cond:
        gate.cond.notify_all()
    t.join(3)
    assert out == ["gone"] and gate.view()["waiting"] == 0
    gate.leave(first)


# ── through the guard ────────────────────────────────────────────────────────────────────────

def test_the_test_agents_requests_and_the_test_door_are_the_tests(guard):
    Upstream.hold = threading.Event()
    first = ask(guard, named("Alex")).getresponse()
    first.read1(100)
    by_name = ask(guard, named(BENCH))
    # in line before the next is sent: each request has a thread of its own in the guard, so the one sent second
    # could take its place first (13 Dec: 'direct' was passed on before 'hello')
    assert until(lambda: call(guard)[1]["queue"]["test_waiting"] == 1)
    by_door = ask(guard, {"model": "example/model-b", "messages": [{"role": "user", "content": "direct"}]}, "/test/v1/chat/completions")
    line = until(lambda: len(call(guard)[1]["queue"]["line"]) == 2 and call(guard)[1]["queue"]["line"])
    assert [r["who"] for r in line] == ["test", "test"] and call(guard)[1]["queue"]["test_waiting"] == 2
    household = ask(guard, named("Robin", "later, and still first"))
    line = until(lambda: len(call(guard)[1]["queue"]["line"]) == 3 and call(guard)[1]["queue"]["line"])
    assert [r["who"] for r in line] == ["person", "test", "test"]
    Upstream.hold.set()
    for c in (household, by_name, by_door):
        assert b"three" in c.getresponse().read()
    sent = [b for p, b in Upstream.seen if p == "/v1/chat/completions"]
    assert [b["messages"][-1]["content"] for b in sent] == ["hello", "later, and still first", "hello", "direct"]
    # under the test door the request is passed on as sent: the test measures the model, not the guard's additions
    assert "presence_penalty" not in sent[3] and "presence_penalty" in sent[2]
    rows = until(lambda: len(call(guard)[1]["recent"]) == 4 and call(guard)[1]["recent"])
    assert [r["who"] for r in rows] == ["person", "person", "test", "test"] and rows[3]["m"] == "example/model-b"
    assert call(guard)[1]["test_agents"] == [BENCH.lower()]


def test_one_call_drops_everything_of_the_test_and_nothing_of_the_households(guard):
    Upstream.hold = threading.Event()
    running = ask(guard, named(BENCH, "running")).getresponse()
    assert running.read1(100) == b"data: one\n\n"
    waiting = ask(guard, named(BENCH, "waiting"))
    household = ask(guard, named("Alex", "mine"))
    until(lambda: call(guard)[1]["queue"]["waiting"] == 2)
    assert call(guard, "POST", "/guard/drop", {"who": "person"})[0] == 400
    assert call(guard, "POST", "/guard/drop", {"who": "test"}) == (200, {"ok": True, "stopped": 1, "dropped": 1})
    assert "Stopped." in running.read().decode()                 # the caller's turn ends: it does not ask again
    assert "Stopped." in waiting.getresponse().read().decode()
    Upstream.hold.set()
    assert b"three" in household.getresponse().read()            # the household's request was not touched
    said = [b["messages"][-1]["content"] for p, b in Upstream.seen if p != "closed"]
    assert said == ["running", "mine"]                           # the waiting test request never reached the model
    assert call(guard, "POST", "/guard/drop", {"who": "test"})[1] == {"ok": True, "stopped": 0, "dropped": 0}


def test_a_test_reply_is_cut_for_a_household_request_that_has_waited(guard):
    Upstream.hold = threading.Event()
    test = ask(guard, named(BENCH, "slow test")).getresponse()
    assert test.read1(100) == b"data: one\n\n"
    household = ask(guard, named("Alex", "mine"))
    started = time.time()
    with pytest.raises((http.client.IncompleteRead, ConnectionError, OSError)):
        while test.read1(100):                               # cut without a closing chunk: its caller asks again
            pass
    assert time.time() - started < 4                           # the bound here is 0.3 s
    until(lambda: any(b["messages"][-1]["content"] == "mine" for p, b in Upstream.seen if p != "closed"))
    Upstream.hold.set()
    assert b"three" in household.getresponse().read()
    rows = until(lambda: len(call(guard)[1]["recent"]) == 2 and call(guard)[1]["recent"])
    assert [(r["who"], r["status"]) for r in rows] == [("test", "yielded"), ("person", 200)]


def test_a_household_reply_is_never_cut_for_another(guard):
    Upstream.hold = threading.Event()
    first = ask(guard, named("Alex", "long")).getresponse()
    assert first.read1(100) == b"data: one\n\n"
    second = ask(guard, named("Robin", "waits"))
    time.sleep(0.8)                                            # well past the test's bound
    assert call(guard)[1]["queue"]["running"] == 1 and call(guard)[1]["queue"]["waiting"] == 1
    Upstream.hold.set()
    assert b"three" in first.read() and second.getresponse().status == 200


def test_a_waiting_test_request_is_dropped_when_its_caller_hangs_up(guard):
    Upstream.hold = threading.Event()
    first = ask(guard, named("Alex")).getresponse()
    first.read1(100)
    gone = ask(guard, named(BENCH, "nobody waits for this"))
    until(lambda: call(guard)[1]["queue"]["waiting"] == 1)
    gone.sock.close()                                          # the caller gave up (the gateway's 900 s, say)
    with_guard = until(lambda: call(guard)[1]["queue"]["waiting"] == 0, tries=160)
    assert with_guard
    Upstream.hold.set()
    first.read()
    time.sleep(0.3)
    assert [b["messages"][-1]["content"] for p, b in Upstream.seen if p != "closed"] == ["hello"]


def test_a_test_request_stops_when_its_caller_hangs_up_while_the_model_reads(guard):
    Upstream.silent = threading.Event()                        # the model reads the prompt: not a byte back
    c = ask(guard, named(BENCH, "a long prompt"))
    until(lambda: call(guard)[1]["queue"]["running"] == 1 and Upstream.seen)
    c.sock.close()
    assert until(lambda: call(guard)[1]["queue"]["running"] == 0, tries=160)      # the model is free again
    assert until(lambda: call(guard)[1]["recent"] and call(guard)[1]["recent"][-1]["status"] == "gone")   # its row comes just after
    # a household caller is not watched this way (only the test's, unless GUARD_DROP_GONE=all)
    h = ask(guard, named("Alex", "household"))
    until(lambda: call(guard)[1]["queue"]["running"] == 1)
    h.sock.close()
    time.sleep(2.5)
    assert call(guard)[1]["queue"]["running"] == 1
    Upstream.silent.set()


def test_the_tool_a_test_reply_calls_is_named_and_checked_against_those_offered():
    assert model_guard.offered_tools(json.dumps({"tools": [{"type": "function", "function": {"name": "memory"}},
                                                           {"name": "terminal"}]}).encode()) == {"memory", "terminal"}
    assert model_guard.offered_tools(b"not json") == set()


def test_the_guard_is_told_the_test_agents_names():
    agents = {"alex": {"name": "alex", "display_name": "Juno"}, "bench": {"name": "bench", "display_name": BENCH, "role": "test"},
              "probe": {"name": "probe", "role": "test"}}
    assert model_gateway.test_names(agents) == [BENCH, "probe"]
