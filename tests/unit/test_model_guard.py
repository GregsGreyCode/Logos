"""gateway/model_guard.py: pass traffic through; wait up to a minute for a model server that is off or full."""
import http.client
import json
import socket
import struct
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from gateway import model_guard


class Upstream(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    seen = []
    hold = None          # a threading.Event: the rest of a stream waits for it (the test has the first piece)

    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path == "/api/v1/models":          # LM Studio's own list, with reasoning options
            body = json.dumps({"models": [
                {"key": "qwen/q", "capabilities": {"reasoning": {"allowed_options": ["off", "on"], "default": "on"}}},
                {"key": "graded/m", "capabilities": {"reasoning": {"allowed_options": ["off", "minimal", "low"]}}}]}).encode()
        else:
            body = json.dumps({"data": [{"id": "qwen/q"}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        sent = self.rfile.read(int(self.headers["Content-Length"]))
        Upstream.seen.append((self.path, self.headers.get("Authorization"), json.loads(sent)))
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        for word in ("one", "two", "three"):
            data = f"data: {word}\n\n".encode()
            self.wfile.write(b"%x\r\n%s\r\n" % (len(data), data))
            self.wfile.flush()
            if word == "one" and Upstream.hold is not None:
                Upstream.hold.wait(5)
            time.sleep(0.15)
        self.wfile.write(b"0\r\n\r\n")


def serve(handler):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


@pytest.fixture
def guard():
    up = serve(Upstream)
    g = serve(model_guard.make_handler(f"http://127.0.0.1:{up.server_address[1]}", connect_timeout=1))
    yield g.server_address[1]
    g.shutdown(); up.shutdown()


def test_a_plain_request_passes_through(guard):
    conn = http.client.HTTPConnection("127.0.0.1", guard, timeout=5)
    conn.request("GET", "/v1/models")
    r = conn.getresponse()
    assert r.status == 200 and json.loads(r.read()) == {"data": [{"id": "qwen/q"}]}


def test_a_streamed_reply_arrives_piece_by_piece(guard):
    Upstream.seen.clear()
    # The server sends the rest only once the first piece is here (4 Dec: "first within 0.14 s" of pieces 0.15 s apart
    # was within the reach of a busy machine): held back until the end, the first read would wait for good (5 s, then fail).
    Upstream.hold = threading.Event()
    conn = http.client.HTTPConnection("127.0.0.1", guard, timeout=5)
    body = json.dumps({"model": "qwen/q", "stream": True})
    conn.request("POST", "/v1/chat/completions", body=body,
                 headers={"Content-Type": "application/json", "Authorization": "Bearer local"})
    try:
        r = conn.getresponse()
        first = r.read1(100)
    finally:
        Upstream.hold.set()
        Upstream.hold = None
    rest = r.read()
    assert r.status == 200 and r.getheader("Content-Type") == "text/event-stream"
    assert first == b"data: one\n\n"          # not held back until the end (it would come with the rest)
    assert rest == b"data: two\n\ndata: three\n\n"
    assert Upstream.seen == [("/v1/chat/completions", "Bearer local",
                             {"model": "qwen/q", "stream": True, "presence_penalty": model_guard.PRESENCE_PENALTY})]


_held = {}


@pytest.fixture(autouse=True)
def _let_go_of_held_ports():
    yield
    for port in list(_held):
        release(port)


def free_port():
    """A port nothing listens on, held (bound, never listening) until the test ends, so connecting is
    refused. A port merely picked and let go could be taken by another xdist worker's test server
    meanwhile: then the guard reached a real server ("assert 401 == 503", flaky in CI)."""
    sk = socket.socket()
    sk.bind(("127.0.0.1", 0))
    port = sk.getsockname()[1]
    _held[port] = sk
    return port


def release(port):
    """Let go of a held port, so a test can start a server on it."""
    sk = _held.pop(port, None)
    if sk is not None:
        sk.close()


def post(port, timeout=10):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    conn.request("POST", "/v1/chat/completions", body=json.dumps({"model": "qwen/q", "stream": True}),
                 headers={"Content-Type": "application/json"})
    return conn.getresponse()


def test_a_server_that_stays_off_is_refused_in_plain_words_after_the_wait():
    g = serve(model_guard.make_handler(f"http://127.0.0.1:{free_port()}", connect_timeout=0.2,
                                       wait=0.5, retry_every=0.1))
    try:
        started = time.monotonic()
        r = post(g.server_address[1])
        error = json.loads(r.read())["error"]
        waited = time.monotonic() - started
        assert r.status == 503 and 0.3 < waited < 2
        assert error["code"] == "model_server_off" and "the AI computer is off" in error["message"]
        assert "LM Studio" not in error["message"]                  # no product names to people
    finally:
        g.shutdown()


def test_after_one_full_wait_the_next_requests_are_answered_at_once():
    """hermes retries and probes a failed call; those must not each wait another minute."""
    g = serve(model_guard.make_handler(f"http://127.0.0.1:{free_port()}", connect_timeout=0.1,
                                       wait=1.5, retry_every=0.1))
    try:
        times = []
        for _ in range(3):
            started = time.monotonic()
            assert post(g.server_address[1]).status == 503
            times.append(time.monotonic() - started)
        # Wide margins: the suite runs in parallel, and a busy machine slowed a 0.3 s bound (23 Nov).
        assert times[0] > 1.2 and times[1] < 0.75 and times[2] < 0.75
    finally:
        g.shutdown()


def test_lookups_do_not_wait_for_a_server_that_is_off():
    g = serve(model_guard.make_handler(f"http://127.0.0.1:{free_port()}", connect_timeout=0.2, wait=5, retry_every=0.1))
    try:
        conn = http.client.HTTPConnection("127.0.0.1", g.server_address[1], timeout=5)
        started = time.monotonic()
        conn.request("GET", "/v1/models")
        assert conn.getresponse().status == 503 and time.monotonic() - started < 1
    finally:
        g.shutdown()


def test_a_request_waits_for_a_server_that_comes_back():
    port = free_port()
    g = serve(model_guard.make_handler(f"http://127.0.0.1:{port}", connect_timeout=0.2, wait=5, retry_every=0.1))
    up = None
    try:
        def start_later():
            nonlocal up
            time.sleep(0.4)
            release(port)
            up = ThreadingHTTPServer(("127.0.0.1", port), Upstream)
            up.daemon_threads = True
            threading.Thread(target=up.serve_forever, daemon=True).start()
        threading.Thread(target=start_later, daemon=True).start()
        r = post(g.server_address[1])
        assert r.status == 200 and r.read() == b"data: one\n\ndata: two\n\ndata: three\n\n"
    finally:
        g.shutdown()
        if up:
            up.shutdown()


class FullOnce(Upstream):
    """LM Studio with its shared context in use: refuses the first ``refusals`` requests inside the stream."""
    refusals, calls = 1, 0

    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        FullOnce.calls += 1
        if FullOnce.calls <= FullOnce.refusals:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            data = b'data: {"error":{"code":500,"message":"Context size has been exceeded.","type":"server_error"}}\n\n'
            self.wfile.write(b"%x\r\n%s\r\n0\r\n\r\n" % (len(data), data))
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        data = b"data: answer\n\n"
        self.wfile.write(b"%x\r\n%s\r\n0\r\n\r\n" % (len(data), data))


def test_a_full_context_is_waited_out_and_the_request_sent_again():
    FullOnce.refusals, FullOnce.calls = 2, 0
    up = serve(FullOnce)
    g = serve(model_guard.make_handler(f"http://127.0.0.1:{up.server_address[1]}", wait=5, retry_every=0.1))
    try:
        r = post(g.server_address[1])
        assert r.status == 200 and r.read() == b"data: answer\n\n" and FullOnce.calls == 3
    finally:
        g.shutdown(); up.shutdown()


def test_a_context_that_stays_full_is_passed_on_after_the_wait():
    FullOnce.refusals, FullOnce.calls = 99, 0
    up = serve(FullOnce)
    g = serve(model_guard.make_handler(f"http://127.0.0.1:{up.server_address[1]}", wait=0.35, retry_every=0.1))
    try:
        r = post(g.server_address[1])
        assert b"Context size has been exceeded" in r.read() and 2 <= FullOnce.calls <= 5
    finally:
        g.shutdown(); up.shutdown()


def test_health_finds_a_server_that_is_back():
    up = serve(Upstream)
    g = serve(model_guard.make_handler(f"http://127.0.0.1:{up.server_address[1]}", connect_timeout=0.5))
    try:
        conn = http.client.HTTPConnection("127.0.0.1", g.server_address[1], timeout=5)
        conn.request("GET", "/guard/health")
        h = json.loads(conn.getresponse().read())
        assert {k: h[k] for k in ("ok", "model_server_off", "off_since")} == {
            "ok": True, "model_server_off": False, "off_since": None}
        assert h["queue"]["running"] == 0 and h["queue"]["slots"] >= 1          # the queue is on show
    finally:
        g.shutdown(); up.shutdown()


def test_the_guard_health_reports_an_off_server():
    g = serve(model_guard.make_handler(f"http://127.0.0.1:{free_port()}", connect_timeout=0.2,
                                       wait=0.1, retry_every=0.1))
    try:
        def health():
            conn = http.client.HTTPConnection("127.0.0.1", g.server_address[1], timeout=5)
            conn.request("GET", "/guard/health")
            return json.loads(conn.getresponse().read())
        h = health()                              # the health check itself finds the server off
        assert h["ok"] and h["model_server_off"] is True and h["off_since"] > 0
        assert post(g.server_address[1]).status == 503
        assert health()["off_since"] == h["off_since"]
    finally:
        g.shutdown()


def test_fix_reasoning_gives_the_nearest_level_a_model_takes():
    path = "/v1/chat/completions"

    def fix(effort, levels):
        body = {"model": "qwen/four", "reasoning_effort": effort, "messages": []}
        return json.loads(model_guard.fix_reasoning(path, json.dumps(body).encode(), lambda m: levels)).get("reasoning_effort")
    qwen4 = ["low", "high", "xhigh"]                       # what llama-server publishes for Qwen4's template
    assert fix("medium", qwen4) == "high"                  # equally near low and high: the higher
    assert fix("minimal", qwen4) == "low" and fix("max", qwen4) == "xhigh"
    assert fix("low", qwen4) == "low" and fix("xhigh", qwen4) == "xhigh"       # one it takes: untouched
    assert fix("none", qwen4) == "none"                    # off stays off (the house speaker)
    assert fix("medium", []) == "medium"                   # levels unknown: untouched
    assert fix("odd", qwen4) == "odd"                      # not a level this knows: untouched


def test_fix_reasoning_only_touches_on_off_models():
    opts = {"qwen/q": ["off", "on"], "graded/m": ["off", "minimal", "low"]}.get
    path = "/v1/chat/completions"
    def fixed(body, p=path):
        return json.loads(model_guard.fix_reasoning(p, json.dumps(body).encode(), lambda m: opts(m) or []))
    assert fixed({"model": "qwen/q", "reasoning_effort": "medium", "x": 1}) == {"model": "qwen/q", "x": 1}
    assert fixed({"model": "qwen/q", "reasoning_effort": "none"})["reasoning_effort"] == "none"      # off stays off
    assert fixed({"model": "graded/m", "reasoning_effort": "low"})["reasoning_effort"] == "low"     # it has levels
    assert fixed({"model": "unknown", "reasoning_effort": "medium"})["reasoning_effort"] == "medium"
    assert fixed({"model": "qwen/q", "reasoning_effort": "medium"}, "/v1/embeddings")["reasoning_effort"] == "medium"
    assert model_guard.fix_reasoning(path, b"not json reasoning_effort", lambda m: ["off", "on"]) == b"not json reasoning_effort"


def test_the_guard_drops_a_level_an_on_off_model_cannot_take(guard):
    Upstream.seen.clear()
    conn = http.client.HTTPConnection("127.0.0.1", guard, timeout=5)
    conn.request("POST", "/v1/chat/completions", body=json.dumps({"model": "qwen/q", "reasoning_effort": "medium",
                                                                  "messages": []}),
                 headers={"Content-Type": "application/json"})
    conn.getresponse().read()
    (path, _auth, sent), = Upstream.seen
    assert path == "/v1/chat/completions" and "reasoning_effort" not in sent and sent["model"] == "qwen/q"


def test_the_pc_thinking_level_wins_over_the_agents_ask():
    """A model the PC runs at a set thinking level keeps it: llama-server lets a request's reasoning_effort
    override its own --chat-template-kwargs, so hermes' "medium" (made "high") would undo a "-low" copy (14 Dec)."""
    path = "/v1/chat/completions"
    pc = {"qwen/four-low": "low", "qwen/four-off": "off", "qwen/four-x": "xhigh"}

    def fix(model, effort, levels=("low", "high", "xhigh")):
        body = {"model": model, "reasoning_effort": effort, "messages": []}
        out = json.loads(model_guard.fix_reasoning(path, json.dumps(body).encode(), lambda m: list(levels),
                                                   lambda m: pc.get(m, "default")))
        return out.get("reasoning_effort", "(dropped)")
    assert fix("qwen/four-low", "medium") == "low"           # hermes' ask: the PC's level instead
    assert fix("qwen/four-low", "high") == "low" and fix("qwen/four-x", "medium") == "xhigh"
    assert fix("qwen/four-off", "medium") == "none"          # off on the PC: no thinking
    assert fix("qwen/four-low", "none") == "none"            # a request asking for no thinking keeps it
    assert fix("qwen/four", "medium") == "high"              # "default": as before
    assert fix("qwen/four-low", "medium", ()) == "low"       # levels unknown: the PC's level all the same
    assert fix("qwen/four-low", "medium", ("off", "on")) == "(dropped)"   # a level it cannot take: the server's own
    # the guard itself: from its settings, and from the running model's command line as llama-swap shows it
    assert model_guard.thinking_in('llama-server.exe -m "a.gguf" --jinja --metrics '
                                   '--chat-template-kwargs "{\\"reasoning_effort\\":\\"low\\"}"\n') == "low"
    assert model_guard.thinking_in('llama-server --chat-template-kwargs "{\"reasoning_effort\":\"xhigh\"}"') == "xhigh"
    assert model_guard.thinking_in("llama-server --jinja --reasoning-budget 0") == "off"
    assert model_guard.thinking_in("llama-server --jinja --reasoning-budget 0512 --metrics") == "default"
    assert model_guard.thinking_in("llama-server --jinja --metrics") == "default"


def test_the_guard_sends_the_pc_thinking_level():
    Upstream.seen.clear()
    up = serve(Upstream)
    g = serve(model_guard.make_handler(f"http://127.0.0.1:{up.server_address[1]}", connect_timeout=1,
                                       pc_thinking={"qwen/low": "low"}))
    try:
        for model in ("qwen/low", "lm-studio/qwen/low"):        # the gateway may put its provider's name first
            conn = http.client.HTTPConnection("127.0.0.1", g.server_address[1], timeout=5)
            conn.request("POST", "/v1/chat/completions", body=json.dumps(
                {"model": model, "reasoning_effort": "medium", "messages": []}), headers={"Content-Type": "application/json"})
            conn.getresponse().read()
        assert [sent["reasoning_effort"] for _p, _a, sent in Upstream.seen] == ["low", "low"]
    finally:
        g.shutdown(); up.shutdown()


def test_a_model_just_swapped_in_has_its_levels_looked_up_within_seconds(monkeypatch):
    """Its reasoning levels unknown, the guard asks again soon, not in ten minutes (14 Dec: "medium" got a 400)."""
    monkeypatch.setattr(model_guard, "OPTIONS_UNKNOWN_TTL", 0.0)
    listed = []

    class Swapped(Upstream):
        def do_GET(self):
            if self.path == "/api/v1/models":
                body = json.dumps({"models": [{"key": k, "capabilities": {"reasoning": {"allowed_options": ["low", "high"]}}}
                                             for k in listed]}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            else:
                super().do_GET()
    Upstream.seen.clear()
    up = serve(Swapped)
    g = serve(model_guard.make_handler(f"http://127.0.0.1:{up.server_address[1]}", connect_timeout=1))
    try:
        def send():
            conn = http.client.HTTPConnection("127.0.0.1", g.server_address[1], timeout=5)
            conn.request("POST", "/v1/chat/completions", body=json.dumps(
                {"model": "qwen/new", "reasoning_effort": "medium", "messages": []}), headers={"Content-Type": "application/json"})
            conn.getresponse().read()
        send()                                       # not listed yet: passed unchanged
        listed.append("qwen/new")
        send()                                       # listed now: asked again at once, not after OPTIONS_TTL
        assert [sent["reasoning_effort"] for _p, _a, sent in Upstream.seen] == ["medium", "high"]
    finally:
        g.shutdown(); up.shutdown()


def test_add_presence_penalty_only_when_unset():
    path = "/v1/chat/completions"
    out = json.loads(model_guard.add_presence_penalty(path, json.dumps({"model": "m", "messages": []}).encode()))
    assert out["presence_penalty"] == model_guard.PRESENCE_PENALTY
    own = json.dumps({"model": "m", "presence_penalty": 0.2}).encode()
    assert model_guard.add_presence_penalty(path, own) == own                  # the caller's own value wins
    other = json.dumps({"model": "m"}).encode()
    assert model_guard.add_presence_penalty("/v1/embeddings", other) == other  # chat requests only
    assert model_guard.add_presence_penalty(path, b"not json") == b"not json"
    assert model_guard.add_presence_penalty(path, b"[1]") == b"[1]"


def test_presence_penalty_for_every_model_name_and_a_scheduled_job_too():
    """7 Dec: a scheduled job that went round in circles. The guard's penalty does not look at the model's name, so the
    agents' ids as the model gateway passes them (with the provider first) get it, and so does a job's request. Only
    the request's own field counts: a message that mentions the word no longer leaves the request without one."""
    path = "/v1/chat/completions"
    for model in ("lm-studio/qwen/qwen3.6-35b-a3b", "qwen/qwen3.6-35b-a3b", "some/other-model"):
        job = {"model": model, "stream": True, "messages": [
            {"role": "user", "content": "[IMPORTANT: You are running as a scheduled cron job.] Noticeboard check."},
            {"role": "tool", "content": "docs: the guard sets presence_penalty 1.5"}]}
        out = json.loads(model_guard.add_presence_penalty(path, json.dumps(job).encode()))
        assert out["presence_penalty"] == model_guard.PRESENCE_PENALTY, model
        assert model_guard.priority(json.dumps(job).encode()) == model_guard.SCHEDULED


def test_a_model_gets_its_own_cards_sampling_not_another_models():
    """11 Dec: Qwen4 had been tried with the presence penalty Qwen3.6 needs and the server's default temperature. Its
    card asks for other figures, and different ones with thinking off. A field the request sets is kept."""
    path = "/v1/chat/completions"
    go = lambda req: json.loads(model_guard.add_presence_penalty(path, json.dumps(req).encode()))
    for model in ("qwen/qwen4-35b-a3b", "lm-studio/qwen/qwen4-35b-a3b"):
        out = go({"model": model, "messages": []})
        assert (out["temperature"], out["top_p"], out["top_k"], out["presence_penalty"]) == (1.0, 0.95, 20, 0.0), model
        quick = go({"model": model, "messages": [], "reasoning_effort": "none"})
        assert (quick["temperature"], quick["top_p"], quick["top_k"], quick["presence_penalty"]) == (0.7, 0.8, 20, 1.5)
        own = go({"model": model, "messages": [], "temperature": 0.2, "presence_penalty": 0.5})
        assert (own["temperature"], own["presence_penalty"], own["top_k"]) == (0.2, 0.5, 20)
    old = go({"model": "qwen/qwen3.6-35b-a3b", "messages": []})
    assert old["presence_penalty"] == model_guard.PRESENCE_PENALTY and "temperature" not in old and "top_k" not in old


def test_the_qwen4_copy_with_a_penalty_gets_the_card_and_the_penalty_while_thinking():
    """14 Dec: a copy of Qwen4 on the PC for the testing ground, "qwen/qwen4-35b-a3b-pp", is a Qwen4 to the pattern
    but must think with presence_penalty 1.5 (workaround guard-sampling-qwen4-pp); every other figure is the card's,
    and the plain Qwen4 and its smaller copy keep none."""
    path = "/v1/chat/completions"
    go = lambda req: json.loads(model_guard.add_presence_penalty(path, json.dumps(req).encode()))
    for model in ("qwen/qwen4-35b-a3b-pp", "lm-studio/qwen/qwen4-35b-a3b-pp"):
        out = go({"model": model, "messages": []})
        assert (out["temperature"], out["top_p"], out["top_k"], out["presence_penalty"]) == (1.0, 0.95, 20, 1.5), model
        quick = go({"model": model, "messages": [], "reasoning_effort": "none"})
        assert (quick["temperature"], quick["top_p"], quick["top_k"], quick["presence_penalty"]) == (0.7, 0.8, 20, 1.5)
        own = go({"model": model, "messages": [], "presence_penalty": 0.5})
        assert own["presence_penalty"] == 0.5
    for model in ("qwen/qwen4-35b-a3b", "qwen/qwen4-35b-a3b-iq3"):
        assert go({"model": model, "messages": []})["presence_penalty"] == 0.0, model
    assert model_guard.sampling_for("qwen/qwen4-35b-a3b")["presence_penalty"] == 0.0     # the copy changed nothing shared
    from gateway import testing_ground
    reg = {e["id"]: e for e in testing_ground.load_registry()}
    assert testing_ground.applies(reg["guard-sampling-qwen4-pp"], "qwen/qwen4-35b-a3b-pp")
    assert not testing_ground.applies(reg["guard-sampling-qwen4-pp"], "qwen/qwen4-35b-a3b")


# ── the queue ────────────────────────────────────────────────────────────────

def run_in_thread(fn, *args):
    out = {}
    t = threading.Thread(target=lambda: out.setdefault("r", fn(*args)), daemon=True)
    t.start()
    return t, out


def test_estimate_priority_and_usage():
    body = json.dumps({"model": "m", "messages": [{"role": "user", "content": "x" * 700}]}).encode()
    assert model_guard.estimate(body) == int(len(body) / model_guard.BYTES_PER_TOKEN) + model_guard.REPLY_RESERVE
    small = json.dumps({"model": "m", "max_tokens": 100}).encode()
    assert model_guard.estimate(small) == int(len(small) / model_guard.BYTES_PER_TOKEN) + 100
    assert model_guard.priority(b'... [IMPORTANT: You are running as a scheduled cron job. ...') == model_guard.SCHEDULED
    assert model_guard.priority(body) == model_guard.PERSON
    assert model_guard.usage(b'data: {"usage": {"prompt_tokens": 5120, "completion_tokens": 311}}\n\n') == {
        "prompt_tokens": 5120, "completion_tokens": 311}
    assert model_guard.usage(b"data: [DONE]") == {}


def test_pictures_count_a_fixed_cost_not_their_base64_text():
    # 27 Nov: two 720x1600 phone screenshots (~118,000 base64 characters each) made a ~42,000-token
    # conversation look like 119,000 tokens, more than the loaded window.
    picture = "data:image/jpeg;base64," + "A" * 118_357
    text = "x" * 150_000
    msgs = [{"role": "system", "content": text}]
    for _ in range(2):
        msgs.append({"role": "user", "content": [{"type": "text", "text": "look"},
                                                  {"type": "image_url", "image_url": {"url": picture}}]})
    body = json.dumps({"model": "m", "messages": msgs}).encode()
    est = model_guard.estimate(body)
    assert est < 60_000 < int(len(body) / model_guard.BYTES_PER_TOKEN)   # was ~120,000: over the 96,512 window
    without = json.dumps({"model": "m", "messages": [
        {"role": "system", "content": text},
        *[{"role": "user", "content": [{"type": "text", "text": "look"}, {"type": "image_url", "image_url": {"url": ""}}]}] * 2,
    ]}).encode()
    assert est == int(len(without) / model_guard.BYTES_PER_TOKEN) + 2 * model_guard.IMAGE_TOKENS + model_guard.REPLY_RESERVE
    # a picture given by address costs the same; other shapes of picture part are recognised too
    linked = json.dumps({"model": "m", "messages": [{"role": "user", "content": [
        {"type": "image_url", "image_url": "https://example.invalid/a.jpg"},
        {"type": "image", "source": {"type": "base64", "data": "B" * 50_000}}]}]}).encode()
    assert model_guard.estimate(linked) < 3 * model_guard.IMAGE_TOKENS + model_guard.REPLY_RESERVE
    # odd shapes never raise
    for odd in (b'{"messages": [1, {"content": [2, {"type": "image_url"}]}]}', b'{"messages": null}', b"not json"):
        assert model_guard.estimate(odd) > 0


def test_the_gate_holds_to_its_slots():
    gate = model_guard.Gate(2, lambda: 0)
    a, _, _ = gate.enter(10)
    b, _, _ = gate.enter(10)
    t, out = run_in_thread(gate.enter, 10)
    time.sleep(0.2)
    assert "r" not in out and gate.view()["waiting"] == 1          # the third waits
    gate.leave(a)
    t.join(2)
    assert out["r"][1] > 0.1 and gate.view()["running"] == 2 and gate.view()["queued"] == 1


def test_the_gate_keeps_everything_inside_the_window():
    gate = model_guard.Gate(4, lambda: 96512)
    a, _, _ = gate.enter(70000)
    t, out = run_in_thread(gate.enter, 30000)                      # 100000 would not fit beside it
    time.sleep(0.2)
    assert "r" not in out
    gate.leave(a)
    t.join(2)
    assert "r" in out


def test_one_request_always_runs_alone_however_large():
    gate = model_guard.Gate(2, lambda: 1000)
    ticket, waited, forced = gate.enter(5000)
    assert waited < 0.1 and not forced


def test_a_person_goes_before_scheduled_work():
    gate = model_guard.Gate(1, lambda: 0)
    first, _, _ = gate.enter(10)
    order = []
    def go(prio, name):
        t = gate.enter(10, prio)[0]
        order.append(name)
        gate.leave(t)
    t1 = threading.Thread(target=go, args=(model_guard.SCHEDULED, "digest"), daemon=True)
    t1.start()
    time.sleep(0.1)
    t2 = threading.Thread(target=go, args=(model_guard.PERSON, "gary"), daemon=True)
    t2.start()
    time.sleep(0.1)
    gate.leave(first)
    t1.join(2); t2.join(2)
    assert order == ["gary", "digest"]                             # arrived later, served first


def test_the_house_speaker_goes_first_and_soon_runs_alongside_a_huge_request():
    gate = model_guard.Gate(2, lambda: 96512)
    huge, _, _ = gate.enter(118000)                                   # alone: nothing else fits beside it
    began = time.monotonic()
    ticket, waited, forced = gate.enter(24000, model_guard.SPEAKER, 0.3)
    assert forced and 0.3 <= waited < 1.5 and time.monotonic() - began < 1.5
    gate.leave(ticket)
    gate.leave(huge)
    # with both slots taken it still waits for a free one
    gate.enter(10)
    other, _, _ = gate.enter(10)
    t, out = run_in_thread(gate.enter, 10, model_guard.SPEAKER, 0.1)
    time.sleep(0.4)
    assert "r" not in out
    gate.leave(other)
    t.join(2)
    assert "r" in out


def test_the_speaker_is_recognised_by_its_instructions():
    assert model_guard.priority(b'{"messages":[{"role":"system","content":"x ' + model_guard.WARM_MARK.encode() + b'"}]}') == model_guard.SPEAKER
    assert model_guard.priority(b'{"messages":[]}') == model_guard.PERSON


def test_after_the_longest_wait_it_goes_anyway_if_the_server_has_a_free_slot():
    gate = model_guard.Gate(1, lambda: 0, max_wait=0.3)
    gate.room = 3                                                  # the server still runs 3 slots
    gate.enter(10)
    began = time.monotonic()
    ticket, waited, forced = gate.enter(10)
    assert forced and 0.3 <= waited < 1.5 and time.monotonic() - began < 1.5
    assert gate.view()["forced"] == 1


def test_with_one_slot_on_the_server_a_long_wait_keeps_its_place():
    gate = model_guard.Gate(1, lambda: 0, max_wait=0.2)
    first, _, _ = gate.enter(10)
    t, out = run_in_thread(gate.enter, 10)
    time.sleep(0.6)
    assert "r" not in out and gate.view()["running"] == 1          # never two at once
    gate.leave(first)
    t.join(2)
    assert out["r"][2] is True and gate.view()["forced"] == 0


def _order(gate, arrivals, pause=0.1):
    """Hold the gate, queue ``arrivals`` [(prio, name)] in that order, then release: the order served."""
    first, _, _ = gate.enter(10)
    order, threads = [], []
    def go(prio, name):
        t = gate.enter(10, prio)[0]
        order.append(name)
        time.sleep(0.02)
        gate.leave(t)
    for prio, name in arrivals:
        threads.append(threading.Thread(target=go, args=(prio, name), daemon=True))
        threads[-1].start()
        time.sleep(pause)
    gate.leave(first)
    for t in threads:
        t.join(3)
    return order


def test_the_queue_puts_the_speaker_first_then_chats_in_order_then_background():
    gate = model_guard.Gate(1, lambda: 0)
    order = _order(gate, [(model_guard.SCHEDULED, "digest"), (model_guard.PERSON, "chat 1"),
                          (model_guard.SCHEDULED, "briefing"), (model_guard.PERSON, "chat 2"),
                          (model_guard.SPEAKER, "speaker")])
    assert order == ["speaker", "chat 1", "chat 2", "digest", "briefing"]


def test_background_work_that_waited_long_enough_joins_the_chats_and_is_not_starved():
    gate = model_guard.Gate(1, lambda: 0, age_bump=0.3)
    first, _, _ = gate.enter(10)
    order = []
    def go(prio, name):
        t = gate.enter(10, prio)[0]
        order.append(name)
        gate.leave(t)
    job = threading.Thread(target=go, args=(model_guard.SCHEDULED, "digest"), daemon=True)
    job.start()
    time.sleep(0.5)                                                # older than one age step
    chat = threading.Thread(target=go, args=(model_guard.PERSON, "chat"), daemon=True)
    speaker = threading.Thread(target=go, args=(model_guard.SPEAKER, "speaker"), daemon=True)
    chat.start(); speaker.start()
    time.sleep(0.1)
    line = gate.view()["line"]
    assert [w["who"] for w in line] == ["speaker", "scheduled", "person"]
    gate.leave(first)
    for t in (job, chat, speaker):
        t.join(3)
    assert order == ["speaker", "digest", "chat"]                  # it came before the chat; never before the speaker


def test_one_at_a_time_whatever_slots_the_server_reports():
    up = serve(Upstream)
    try:
        g = serve(model_guard.make_handler(f"http://127.0.0.1:{up.server_address[1]}", connect_timeout=1))
        assert model_guard.SLOTS == 1
        conn = http.client.HTTPConnection("127.0.0.1", g.server_address[1], timeout=5)
        conn.request("GET", model_guard.HEALTH_PATH)
        q = json.loads(conn.getresponse().read())["queue"]
        assert q["slots"] == 1 and q["line"] == []
        g.shutdown()
    finally:
        up.shutdown()


def test_the_gate_follows_the_servers_own_slot_count():
    class Studio(Upstream):
        parallel = 3
        def do_GET(self):
            if self.path != "/api/v1/models":
                return super().do_GET()
            body = json.dumps({"models": [{"key": "qwen/q", "loaded_instances": [
                {"id": "qwen/q", "config": {"context_length": 135168, "parallel": Studio.parallel}}]}]}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
    up = serve(Studio)
    g = serve(model_guard.make_handler(f"http://127.0.0.1:{up.server_address[1]}", connect_timeout=1, slots=2))
    def queue():
        body = json.dumps({"model": "qwen/q", "stream": True}).encode()
        conn = http.client.HTTPConnection("127.0.0.1", g.server_address[1], timeout=5)
        conn.request("POST", "/v1/chat/completions", body=body, headers={"Content-Type": "application/json"})
        conn.getresponse().read()
        conn = http.client.HTTPConnection("127.0.0.1", g.server_address[1], timeout=5)
        conn.request("GET", model_guard.HEALTH_PATH)
        return json.loads(conn.getresponse().read())["queue"]
    try:
        q = queue()
        assert q["slots"] == 2 and q["server_slots"] == 3           # never more than asked for
    finally:
        g.shutdown(); up.shutdown()
    Studio.parallel = 1
    up = serve(Studio)
    g = serve(model_guard.make_handler(f"http://127.0.0.1:{up.server_address[1]}", connect_timeout=1, slots=2))
    try:
        q = queue()
        assert q["slots"] == 1 and q["server_slots"] == 1           # one slot on the server: one at a time
    finally:
        g.shutdown(); up.shutdown()


def test_chats_through_one_slot_take_turns_and_are_logged():
    up = serve(Upstream)
    lines = []
    g = serve(model_guard.make_handler(f"http://127.0.0.1:{up.server_address[1]}", connect_timeout=1,
                                       slots=1, log=lambda line, **kw: lines.append(json.loads(line))))
    def chat():
        conn = http.client.HTTPConnection("127.0.0.1", g.server_address[1], timeout=10)
        conn.request("POST", "/v1/chat/completions", body=json.dumps({"model": "qwen/q", "stream": True}),
                     headers={"Content-Type": "application/json"})
        conn.getresponse().read()
    try:
        threads = [threading.Thread(target=chat, daemon=True) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(10)
        for _ in range(50):                    # the guard logs just after the reply is sent
            if len(lines) == 2:
                break
            time.sleep(0.05)
        assert len(lines) == 2 and all(l["event"] == "chat" and l["status"] == 200 for l in lines)
        assert sorted(l["waited_s"] for l in lines)[1] >= 0.3          # the second waited for the first
        assert all(l["alongside"] == 0 for l in lines)                 # never two at once
        conn = http.client.HTTPConnection("127.0.0.1", g.server_address[1], timeout=5)
        conn.request("GET", model_guard.HEALTH_PATH)
        q = json.loads(conn.getresponse().read())["queue"]
        assert q["served"] == 2 and q["queued"] == 1 and q["slots"] == 1
    finally:
        g.shutdown(); up.shutdown()


def test_health_answers_inside_its_callers_limit_while_the_server_drops_connections(monkeypatch):
    # An off LM Studio (its PC on, the app closed) drops connections instead of refusing them, so
    # the probe runs its whole timeout. The dashboard asks with a 3 s limit (dashboard_api._alive).
    real, seen = socket.create_connection, []

    def dropping(addr, timeout=None, *a, **k):
        if addr[0] != "192.0.2.1":
            return real(addr, timeout, *a, **k)
        seen.append(timeout)
        raise socket.timeout("timed out")

    monkeypatch.setattr(model_guard.socket, "create_connection", dropping)
    g = serve(model_guard.make_handler("http://192.0.2.1:1234", connect_timeout=3.0))
    try:
        conn = http.client.HTTPConnection("127.0.0.1", g.server_address[1], timeout=3)
        conn.request("GET", "/guard/health")
        assert json.loads(conn.getresponse().read())["model_server_off"] is True
        assert seen and max(seen) <= model_guard.HEALTH_PROBE < 3
    finally:
        g.shutdown()


def test_a_caller_that_hangs_up_leaves_no_traceback(capsys):
    g = serve(model_guard.make_handler(f"http://127.0.0.1:{free_port()}", connect_timeout=0.3))
    try:
        for _ in range(3):
            s = socket.create_connection(("127.0.0.1", g.server_address[1]))
            s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
            s.sendall(b"GET /guard/health HTTP/1.1\r\nHost: x\r\n\r\n")
            s.close()                                   # reset: gone before the probe ends
        time.sleep(0.8)
    finally:
        g.shutdown()
    assert "Traceback" not in capsys.readouterr().err


# ── F33: the loop watch ───────────────────────────────────────────────────────

LOOP = ("Wait, the user asked about holding the button. Let me check that again. Actually, hold, then "
        "swipe up to send or down to cancel. But is that what they meant? Let me re-read. ")
def _thinking(n=400, seed=7):
    """Varied, non-repeating text standing in for real thinking (real replies score under 5)."""
    import random
    rnd = random.Random(seed)
    words = ("the user asked about calendar events tomorrow morning dentist appointment bins collection "
             "rent payment trains delayed Béla wedding tiles kitchen budget shopping list milk eggs check "
             "whether brain page notes mention previous conversation answer briefly politely include time "
             "source date maybe ask clarify first second third option better worse because however then").split()
    return [" ".join(rnd.choice(words) for _ in range(rnd.randint(12, 30))) + ". " for _ in range(n)]


THINK = _thinking()


class Thinker(BaseHTTPRequestHandler):
    """Streams thinking as LM Studio does, looping or not, then an answer. Records each request body."""
    protocol_version = "HTTP/1.1"
    pieces: list = []
    bodies: list = []
    delay = 0.0

    def log_message(self, *a):
        pass

    def do_POST(self):
        Thinker.bodies.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        try:
            for piece in Thinker.pieces + ["\n\n"]:
                time.sleep(Thinker.delay)
                ev = b"data: " + json.dumps({"choices": [{"delta": {"reasoning_content": piece}}]}).encode() + b"\n\n"
                self.wfile.write(b"%x\r\n%s\r\n" % (len(ev), ev)); self.wfile.flush()
            for ev in (b'data: {"choices": [{"delta": {"content": "Hold, then swipe up."}}]}\n\n', b"data: [DONE]\n\n"):
                self.wfile.write(b"%x\r\n%s\r\n" % (len(ev), ev))
            self.wfile.write(b"0\r\n\r\n")
        except OSError:
            pass


def guard_on(up, logs):
    return serve(model_guard.make_handler(f"http://127.0.0.1:{up.server_address[1]}",
                                          log=lambda line, **_: logs.append(line)))


def test_the_loop_score_tells_thinking_from_circles():
    assert model_guard.compress_ratio("".join(THINK)[-model_guard.LOOP_WINDOW:]) < 5
    assert model_guard.compress_ratio((LOOP * 200)[-model_guard.LOOP_WINDOW:]) > 20


def chat(port, req):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    conn.request("POST", "/v1/chat/completions", body=json.dumps(req), headers={"Content-Type": "application/json"})
    return conn.getresponse().read()


def test_thinking_that_loops_is_cut_without_a_closing_chunk():
    Thinker.pieces, Thinker.bodies, logs = [LOOP] * 400, [], []
    up = serve(Thinker); g = guard_on(up, logs)
    try:
        with pytest.raises(http.client.IncompleteRead):  # a dropped stream (hermes, through Bifrost, retries it)
            chat(g.server_address[1], {"model": "qwen/q", "stream": True})
        time.sleep(0.2)
        line = json.loads(logs[-1])
        assert line["status"] == "loop_cut" and line["loop_ratio"] >= model_guard.LOOP_RATIO
        assert line["chars"] < len(LOOP) * 400 / 2         # cut early, not at the end
    finally:
        g.shutdown(); up.shutdown()


def test_the_same_request_after_a_cut_goes_a_little_warmer():
    Thinker.pieces, Thinker.bodies, logs = [LOOP] * 400, [], []
    up = serve(Thinker); g = guard_on(up, logs)
    port = g.server_address[1]
    req = {"model": "qwen/q", "stream": True, "messages": [{"role": "user", "content": "voice notes?"}]}
    try:
        for _ in range(2):
            with pytest.raises(http.client.IncompleteRead):
                chat(port, req)
        Thinker.pieces = THINK[:50]                     # a fresh question is not warmed
        chat(port, {**req, "messages": [{"role": "user", "content": "other"}]})
        temps = [b.get("temperature") for b in Thinker.bodies]
        assert temps == [None, 0.9, None]
    finally:
        g.shutdown(); up.shutdown()


def test_long_real_thinking_and_its_answer_pass_whole():
    Thinker.pieces, Thinker.bodies, logs = THINK, [], []
    up = serve(Thinker); g = guard_on(up, logs)
    try:
        body = post(g.server_address[1]).read()
        assert body.endswith(b"data: [DONE]\n\n") and b"swipe up" in body
        time.sleep(0.2)
        line = json.loads(logs[-1])
        assert line["status"] == 200 and 0 < line["loop_ratio"] < model_guard.LOOP_RATIO
    finally:
        g.shutdown(); up.shutdown()


def test_a_repetitive_answer_is_not_watched():
    # A long list in the answer can repeat itself and still be right; only thinking is watched.
    w = model_guard.LoopWatch()
    ev = b'data: ' + json.dumps({"choices": [{"delta": {"content": LOOP}}]}).encode() + b"\n\n"
    assert not any(w.feed(ev) for _ in range(400))


# ── F33 for tool-call arguments (13 Dec: one line written into a memory call's old_text for 243 s) ──

def _tool_events(args: str, index: int = 0, piece: int = 40) -> list:
    """A tool call streamed as LM Studio / llama.cpp do: the name first, then the arguments in small pieces."""
    head = {"choices": [{"delta": {"tool_calls": [{"index": index, "id": "call_1", "type": "function",
                                                   "function": {"name": "memory", "arguments": ""}}]}}]}
    evs = [b"data: " + json.dumps(head).encode() + b"\n\n"]
    for i in range(0, len(args), piece):
        d = {"choices": [{"delta": {"tool_calls": [{"index": index, "function": {"arguments": args[i:i + piece]}}]}}]}
        evs.append(b"data: " + json.dumps(d).encode() + b"\n\n")
    return evs


def _watched(args: str, **kw):
    w = model_guard.LoopWatch()
    for ev in _tool_events(args, **kw):
        if w.feed(ev):
            return w
    return None


def _args(**kw) -> str:
    return json.dumps(kw)[:-1]          # streamed arguments, still open: the model has not finished them


def test_a_line_written_again_and_again_into_a_tool_call_is_cut():
    loop = _args(action="replace", target="memory",
                 old_text="## Family\n- Birthday: 3 June, not 2 June.\n" + "- Birthday: 3 June, not 2 June.\n" * 3000)
    w = _watched(loop)
    assert w is not None and w.why == "tool" and w.tool_worst >= model_guard.TOOL_LOOP_RATIO
    assert w.tool_chars < 20000                       # cut within a few thousand tokens, not after 75,000 characters


def test_a_long_period_loop_in_tool_arguments_is_cut_by_its_verbatim_repeats():
    import random
    rnd = random.Random(3)
    block = " ".join(rnd.choice("tiles kitchen rent bins train budget dentist milk".split()) for _ in range(400))
    w = _watched(_args(content=(block + "\n") * 30))
    assert w is not None and w.why == "tool" and w.tool_worst < model_guard.TOOL_LOOP_RATIO


def test_a_loop_in_a_second_tool_call_is_cut_too():
    w = model_guard.LoopWatch()
    fine = _tool_events(_args(path="notes.md", content="".join(THINK[:40])), index=0)
    loop = _tool_events(_args(old_text="- Birthday: 3 June, not 2 June.\n" * 3000), index=1)
    assert not any(w.feed(ev) for ev in fine)
    assert any(w.feed(ev) for ev in loop)


def test_long_tool_arguments_that_do_not_loop_pass():
    import random
    rnd = random.Random(1)
    source = open(model_guard.__file__, encoding="utf-8").read()
    events = [{"id": f"evt-{rnd.randint(1000, 99999)}", "title": rnd.choice(["Dentist", "Bins", "Rent", "Lunch"]),
               "start": f"2026-12-{rnd.randint(1, 28):02d}T{rnd.randint(7, 20):02d}:00:00",
               "calendar": rnd.choice(["Household", "Other"]), "all_day": False} for _ in range(500)]
    table = "| Date | Item | Amount | Category |\n|---|---|---|---|\n" + "".join(
        f"| 2026-{rnd.randint(1, 12):02d}-{rnd.randint(1, 28):02d} | {rnd.choice(['milk', 'eggs', 'rent', 'gas'])} "
        f"| {rnd.randint(1, 900)}.{rnd.randint(0, 99):02d} | {rnd.choice(['food', 'home', 'travel'])} |\n"
        for _ in range(800))
    alike = [{"id": i, "done": False, "calendar": "Household", "colour": "yellow", "all_day": False,
              "reminder": None, "notes": ""} for i in range(800)]
    for args in (_args(path="gateway/model_guard.py", content=source),            # a long file write
                 _args(to="someone@example.org", subject="Plans", body="".join(THINK)),   # a long email body
                 json.dumps({"events": events}), json.dumps({"events": events}, indent=2),   # a JSON list
                 _args(content=table),                                            # a markdown table
                 _args(content="".join(f"- [ ] Item {i}\n" for i in range(3000))),  # a numbered checklist
                 json.dumps({"items": alike}, indent=2)):                         # objects alike but for an id
        assert len(args) > 2 * model_guard.LOOP_WINDOW
        assert _watched(args) is None, args[:80]


def test_repeats_itself_wants_the_whole_window_repeated():
    assert model_guard.repeats_itself("abcdefgh" * 400)
    assert not model_guard.repeats_itself("".join(THINK)[-12000:])
    assert not model_guard.repeats_itself("intro text that is not part of it " * 3 + "x" * 50 + "loop " * 10)
    assert not model_guard.repeats_itself("".join(f"line {i}\n" for i in range(2000)))


def test_a_tool_call_loop_is_cut_through_the_guard_and_logged():
    class Caller(Thinker):
        def do_POST(self):
            Thinker.bodies.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            try:
                for ev in _tool_events(_args(old_text="- Birthday: 3 June, not 2 June.\n" * 3000)) + [b"data: [DONE]\n\n"]:
                    self.wfile.write(b"%x\r\n%s\r\n" % (len(ev), ev)); self.wfile.flush()
                self.wfile.write(b"0\r\n\r\n")
            except OSError:
                pass

    Thinker.bodies, logs = [], []
    up = serve(Caller); g = guard_on(up, logs)
    req = {"model": "qwen/q", "stream": True, "messages": [{"role": "user", "content": "fix the birthday"}]}
    try:
        for _ in range(2):
            with pytest.raises(http.client.IncompleteRead):
                chat(g.server_address[1], req)
        time.sleep(0.2)
        line = json.loads(logs[-1])
        assert line["status"] == "loop_cut" and line["loop_in"] == "tool_args"
        assert line["loop_ratio"] >= model_guard.TOOL_LOOP_RATIO
        assert [b.get("temperature") for b in Thinker.bodies] == [None, 0.9]   # asked again a little warmer
    finally:
        g.shutdown(); up.shutdown()


def test_health_shows_each_streaming_reply_as_numbers_only():
    Thinker.pieces, Thinker.bodies, Thinker.delay, logs = THINK[:30], [], 0.05, []
    up = serve(Thinker); g = guard_on(up, logs)
    try:
        t = threading.Thread(target=lambda: post(g.server_address[1], timeout=20).read(), daemon=True)
        t.start(); time.sleep(0.8)
        conn = http.client.HTTPConnection("127.0.0.1", g.server_address[1], timeout=5)
        conn.request("GET", "/guard/health")
        live = json.loads(conn.getresponse().read())["live"]
        assert len(live) == 1 and live[0]["who"] == "person" and live[0]["thinking_chars"] > 0
        assert live[0]["answer_chars"] == 0 and set(live[0]) == {"seconds", "who", "thinking_chars", "answer_chars", "loop_ratio"}
        t.join(10)
        # Gone once it finished: the client has the whole reply a moment before the guard's handler has let go of
        # it (4 Dec: CI read it in between), so ask again for a little while.
        for _ in range(50):
            conn = http.client.HTTPConnection("127.0.0.1", g.server_address[1], timeout=5)
            conn.request("GET", "/guard/health")
            live = json.loads(conn.getresponse().read())["live"]
            if not live:
                break
            time.sleep(0.05)
        assert live == []
    finally:
        Thinker.delay = 0.0
        g.shutdown(); up.shutdown()


# ── the model loaded at its window, before LM Studio loads it by itself (23 Nov) ─────────────

class FakeStudio(BaseHTTPRequestHandler):
    """LM Studio's model list, load and unload; ``state`` is shared through the server."""
    def log_message(self, *a):
        pass

    def _json(self, code, data):
        body = json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        st = self.server.state
        self._json(200, {"models": [{"key": k, "loaded_instances": [{"id": i, "config": {"context_length": w}} for i, w in v]}
                                    for k, v in st["loaded"].items()]})

    def do_POST(self):
        st = self.server.state
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        st["calls"].append((self.path, body))
        if self.path == "/api/v1/models/load":
            if st.get("refuse"):
                return self._json(400, {"error": "insufficient system resources"})
            time.sleep(0.2)
            st["loaded"].setdefault(body["model"], []).append((body["model"], body["context_length"]))
            return self._json(200, {"status": "loaded"})
        if self.path == "/api/v1/models/unload":
            for k in st["loaded"]:
                st["loaded"][k] = [x for x in st["loaded"][k] if x[0] != body["instance_id"]]
            st["loaded"] = {k: v for k, v in st["loaded"].items() if v}
            return self._json(200, {"instance_id": body["instance_id"]})
        self._json(404, {})


def studio(loaded=None, refuse=False):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeStudio)
    srv.daemon_threads = True
    srv.state = {"loaded": dict(loaded or {}), "calls": [], "refuse": refuse}
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


QWEN, WIN = "qwen/qwen3.6-35b-a3b", 96512


def loader_for(srv, logs=None):
    return model_guard.Loader("127.0.0.1", srv.server_address[1], {QWEN: WIN}, log=lambda *a, **k: (logs if logs is not None else []).append(a[0]))


def test_a_model_that_is_not_loaded_is_loaded_once_at_its_window_however_many_ask():
    srv = studio()
    try:
        ld, out = loader_for(srv), []
        threads = [threading.Thread(target=lambda: out.append(ld.ensure(QWEN, alone=False))) for _ in range(4)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        loads = [b for p, b in srv.state["calls"] if p.endswith("/load")]
        assert loads == [{"model": QWEN, "context_length": WIN, "flash_attention": True, "offload_kv_cache_to_gpu": True}]
        assert sorted(out) == ["", "", "", "loaded"] and srv.state["loaded"][QWEN] == [(QWEN, WIN)]
    finally:
        srv.shutdown()


def test_a_copy_too_small_is_replaced_only_when_nothing_else_is_running():
    srv = studio({QWEN: [(QWEN, 32768)]})
    try:
        ld = loader_for(srv)
        assert ld.ensure(QWEN, alone=False) == "" and srv.state["calls"] == []     # a reply running: left alone
        assert ld.ensure(QWEN, alone=True) == "reloaded"
        assert srv.state["loaded"][QWEN] == [(QWEN, WIN)]
        assert [p for p, _ in srv.state["calls"]] == ["/api/v1/models/unload", "/api/v1/models/load"]
        assert ld.ensure(QWEN, alone=True) == ""                                     # right now: nothing more
    finally:
        srv.shutdown()


def test_a_copy_loaded_by_hand_at_a_bigger_window_is_left_alone():
    srv = studio({QWEN: [(QWEN, 135168)]})
    try:
        ld = loader_for(srv)
        assert ld.ensure(QWEN, alone=True) == "" and srv.state["calls"] == []
        assert srv.state["loaded"][QWEN] == [(QWEN, 135168)]
    finally:
        srv.shutdown()


def test_two_copies_become_one_keeping_the_biggest():
    srv = studio({QWEN: [(QWEN, 262144), (QWEN + ":2", WIN)]})
    try:
        assert loader_for(srv).ensure(QWEN, alone=True) == "trimmed"
        assert srv.state["loaded"][QWEN] == [(QWEN, 262144)]
        assert [p for p, _ in srv.state["calls"]] == ["/api/v1/models/unload"]
    finally:
        srv.shutdown()


def test_two_small_copies_become_one_at_its_window():
    srv = studio({QWEN: [(QWEN, 8192), (QWEN + ":2", 16384)]})
    try:
        assert loader_for(srv).ensure(QWEN, alone=True) == "reloaded"
        assert srv.state["loaded"][QWEN] == [(QWEN, WIN)]
    finally:
        srv.shutdown()


def test_other_models_and_a_refused_load_leave_things_as_they_were():
    srv = studio(refuse=True)
    try:
        logs = []
        ld = loader_for(srv, logs)
        assert ld.ensure("someone/else", alone=True) == "" and srv.state["calls"] == []
        assert ld.ensure(QWEN, alone=True) == "failed"
        assert "model_load_failed" in logs[-1]
    finally:
        srv.shutdown()


def test_plain_llama_cpp_is_said_once_not_logged_as_a_failure_on_every_request():
    """12 Dec (a clean install against plain llama.cpp): every request logged model_load_failed … /api/v1/models: 404.
    A server that is neither LM Studio nor llama-swap has nothing to load: one note, then nothing is asked."""
    from http.server import BaseHTTPRequestHandler

    class Plain(BaseHTTPRequestHandler):
        def do_GET(self):
            self.server.asked.append(self.path)
            self.send_response(404)
            self.end_headers()
            self.wfile.write(b"File Not Found")

        def log_message(self, *a):
            pass
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Plain)
    srv.daemon_threads, srv.asked = True, []
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        logs = []
        ld = loader_for(srv, logs)
        assert [ld.ensure(QWEN, alone=True) for _ in range(3)] == ["", "", ""]
        assert len(logs) == 1 and "model_server_plain" in logs[0] and "model_load_failed" not in logs[0]
        assert srv.asked == ["/running", "/api/v1/models"]                           # asked once, then left alone
    finally:
        srv.shutdown()


def test_the_windows_come_from_the_agents():
    from gateway import model_gateway
    agents = {"gary": {"model": {"provider": "lmstudio", "default": QWEN, "context_length": 65536, "load_context_length": WIN}},
              "bela": {"model": {"provider": "lmstudio", "default": QWEN, "context_length": 32768}},
              "paid": {"model": {"provider": "anthropic", "default": "claude-x"}}}
    assert model_gateway.load_windows(agents) == {QWEN: WIN}


def test_the_gateways_name_for_the_model_is_understood_too():
    srv = studio()
    try:
        assert loader_for(srv).ensure("lm-studio/" + QWEN, alone=True) == "loaded"
        assert srv.state["loaded"][QWEN] == [(QWEN, WIN)]
    finally:
        srv.shutdown()


def test_the_guard_leaves_llama_swap_to_its_own_config():
    class Swap(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            self.server.calls.append(self.path)
            body = json.dumps({"running": []} if self.path == "/running" else {}).encode()
            self.send_response(200 if self.path == "/running" else 404)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Swap)
    srv.calls = []
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        ld = model_guard.Loader("127.0.0.1", srv.server_address[1], {QWEN: WIN}, log=lambda *a, **k: None)
        assert ld.ensure(QWEN, alone=True) == "" and ld.ensure(QWEN, alone=True) == ""
        assert srv.calls == ["/running"]                       # asked once; nothing loaded or listed
    finally:
        srv.shutdown()


# ── 8 Dec: whose request has the model, who waits and what held it lately (the Models page's queue) ──

def test_agent_of_reads_only_the_name_the_instructions_give():
    def body(soul):
        return json.dumps({"model": "m", "messages": [{"role": "system", "content": soul}, {"role": "user", "content": "x"}]}).encode()
    assert model_guard.agent_of(body("# General\n\n## Your name\n\nIn Logos you are called **Dev agent**: in the chat.")) == "Dev agent"
    assert model_guard.agent_of(body('In Logos you are called **Béla’s "own" agent**: in the chat.')) == 'Béla’s "own" agent'
    assert model_guard.agent_of(body("You are a peer assistant.")) == ""
    assert model_guard.agent_of(b"") == ""


def test_the_gate_says_whose_request_waits():
    gate = model_guard.Gate(1, lambda: 0)
    first, _, _ = gate.enter(10, whose="Household")
    t, out = run_in_thread(gate.enter, 20, model_guard.PERSON, None, "Gary's agent")
    time.sleep(0.1)
    line = gate.view()["line"]
    assert [(w["who"], w["agent"], w["est_tokens"]) for w in line] == [("person", "Gary's agent", 20)]
    gate.leave(first)
    t.join(2)


def test_health_says_what_has_the_model_and_what_held_it_lately(guard):
    Upstream.hold = threading.Event()
    soul = "In Logos you are called **Household**: in the chat."
    body = json.dumps({"model": "qwen/q", "stream": True, "messages": [{"role": "system", "content": soul}]})

    def health():
        c = http.client.HTTPConnection("127.0.0.1", guard, timeout=5)
        c.request("GET", "/guard/health")
        return json.loads(c.getresponse().read())
    conn = http.client.HTTPConnection("127.0.0.1", guard, timeout=5)
    conn.request("POST", "/v1/chat/completions", body=body, headers={"Content-Type": "application/json"})
    try:
        r = conn.getresponse()
        r.read1(100)
        doing = health()["doing"]
        assert len(doing) == 1 and doing[0]["agent"] == "Household" and doing[0]["who"] == "person"
        assert doing[0]["phase"] in ("thinking", "answering") and doing[0]["seconds"] >= 0 and "watch" not in doing[0]
    finally:
        Upstream.hold.set()
        Upstream.hold = None
    r.read()
    for _ in range(40):                              # the record is kept once the reply has ended
        h = health()
        if h["recent"]:
            break
        time.sleep(0.05)
    assert h["doing"] == [] and len(h["recent"]) == 1
    done = h["recent"][0]
    assert done["agent"] == "Household" and done["who"] == "person" and done["status"] == 200
    assert done["seconds"] >= 0 and done["first_s"] >= 0 and done["ended"] > 0
    assert soul not in json.dumps(h)                 # names and numbers, never text


# ── 8 Dec: stopping a request by hand (POST /guard/cancel), running or waiting ──

def _ask(port, body, timeout=5):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    conn.request("POST", "/v1/chat/completions", body=json.dumps(body), headers={"Content-Type": "application/json"})
    return conn


def _guard(port, method="GET", path="/guard/health", body=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    c.request(method, path, body=json.dumps(body) if body is not None else None)
    r = c.getresponse()
    return r.status, json.loads(r.read())


def test_a_running_reply_is_stopped_and_properly_closed(guard):
    Upstream.hold = threading.Event()
    body = {"model": "qwen/q", "stream": True, "messages": [{"role": "user", "content": "long one"}]}
    try:
        r = _ask(guard, body).getresponse()
        assert r.read1(100) == b"data: one\n\n"
        running = _guard(guard)[1]["doing"]
        assert len(running) == 1 and isinstance(running[0]["id"], int)
        assert _guard(guard, "POST", "/guard/cancel", {"id": running[0]["id"]}) == (200, {"stopped": True, "was": "running"})
        rest = r.read().decode()
    finally:
        Upstream.hold.set()
        Upstream.hold = None
    assert "data: two" not in rest                       # the model server's reply stopped coming
    pieces = [json.loads(l[6:]) for l in rest.splitlines() if l.startswith("data: {")]
    assert pieces[0]["choices"][0]["delta"] == {"content": "Stopped."}     # it had no answer yet: it says so
    assert pieces[-1]["choices"][0]["finish_reason"] == "stop" and rest.rstrip().endswith("data: [DONE]")
    for _ in range(40):
        h = _guard(guard)[1]
        if h["recent"]:
            break
        time.sleep(0.05)
    assert h["doing"] == [] and h["recent"][-1]["status"] == "stopped" and h["queue"]["running"] == 0
    # hermes asking again with the same request gets the same answer at once, and the model is not asked
    Upstream.seen.clear()
    again = _ask(guard, body).getresponse()
    assert again.status == 200 and "Stopped." in again.read().decode() and Upstream.seen == []
    assert _guard(guard, "POST", "/guard/cancel", {"id": 99999})[0] == 404


def test_a_waiting_request_is_stopped_before_it_reaches_the_model(guard):
    Upstream.hold = threading.Event()
    try:
        first = _ask(guard, {"model": "qwen/q", "stream": True, "messages": [{"role": "user", "content": "a"}]}).getresponse()
        first.read1(100)
        waiting = _ask(guard, {"model": "qwen/q", "messages": [{"role": "user", "content": "b"}]})
        for _ in range(40):
            line = _guard(guard)[1]["queue"]["line"]
            if line:
                break
            time.sleep(0.05)
        assert len(line) == 1
        Upstream.seen.clear()
        assert _guard(guard, "POST", "/guard/cancel", {"id": line[0]["id"]}) == (200, {"stopped": True, "was": "waiting"})
        r = waiting.getresponse()
        got = json.loads(r.read())
        assert r.status == 200 and got["choices"][0]["message"]["content"] == "Stopped." and got["choices"][0]["finish_reason"] == "stop"
        assert Upstream.seen == [] and _guard(guard)[1]["queue"]["waiting"] == 0
    finally:
        Upstream.hold.set()
        Upstream.hold = None
    first.read()


# ── what a prompt is made of (11 Dec) ───────────────────────────────────────

def _prompt_body(**more):
    sep = model_guard.SEP
    persona = "You are a helper for the household.\n"
    name = "In Logos you are called **Gary's agent**: in the chat.\n"
    rules = "Rules about the brain and the calendar.\n" * 5
    memory = f"{sep}\nMEMORY (your personal notes) [40% - 880/2,200 chars]\n{sep}\nnotes one\n§\nnotes two\n\n{sep}\nUSER PROFILE (who the user is) [10%]\n{sep}\nlikes tea"
    skills = "\n\n## Skills (mandatory)\n<available_skills>\n- one: does a thing\n</available_skills>"
    tail = "\n\nConversation started: Friday, December 11, 2026"
    system = persona + name + rules + memory + skills + tail
    tools = [{"type": "function", "function": {"name": n, "description": "d" * k, "parameters": {"type": "object"}}}
             for n, k in (("mcp_mail_send", 900), ("mcp_logos_web_search_web", 400), ("mcp_homelab_alerts_list", 100), ("terminal", 2000))]
    return {"model": "qwen/q", "messages": [{"role": "system", "content": system}, {"role": "user", "content": "hello there"}],
            "tools": tools, **more}, (persona, name, rules, memory, skills, tail)


def test_a_prompt_is_split_into_its_parts_by_size():
    req, (persona, name, rules, memory, skills, tail) = _prompt_body()
    shape = model_guard.prompt_shape(json.dumps(req).encode())
    c = shape["c"]
    assert c["persona"] == len(persona)
    # each part runs from its own header to the next one (the blank line before a header belongs to the part before it);
    # the memory blocks start at their line of ═
    assert c["rules"] == len(name + rules) and c["memory"] == len(memory) + 2
    assert c["skills"] == len(skills) and c["other"] == len(tail) - 2
    assert sum(c[k] for k in ("persona", "rules", "memory", "skills", "other")) == len(persona + name + rules + memory + skills + tail)
    assert set(shape["groups"]) == {"mail", "logos_web", "homelab_alerts", "built_in"}
    assert [n for n, _ in shape["big"]] == ["terminal", "mcp_mail_send", "mcp_logos_web_search_web", "mcp_homelab_alerts_list"]
    assert shape["big"] == sorted(shape["big"], key=lambda t: -t[1])
    assert shape["msgs"] == 1 and shape["tools_n"] == 4 and shape["pics"] == 0
    assert c["tools"] == len(json.dumps(req["tools"], ensure_ascii=False, separators=(",", ":")))
    assert sum(shape["groups"].values()) == c["tools"] - 5          # the brackets and the three commas of the array
    assert c["talk"] == len(json.dumps(req["messages"][1], ensure_ascii=False))


def test_without_marks_the_system_text_is_rules():
    body = json.dumps({"messages": [{"role": "system", "content": "Be kind."}, {"role": "user", "content": "hi"}]}).encode()
    shape = model_guard.prompt_shape(body)
    assert shape["c"] == {"persona": 0, "rules": 8, "memory": 0, "skills": 0, "other": 0, "tools": 0, "talk": shape["c"]["talk"]}
    assert shape["c"]["talk"] > 0 and shape["big"] == [] and shape["groups"] == {}
    assert model_guard.prompt_shape(b"not json") == {} and model_guard.prompt_shape(b'{"model": "x"}') == {}


def test_pictures_are_counted_not_their_base64():
    img = "data:image/png;base64," + "A" * 50_000
    body = json.dumps({"messages": [{"role": "system", "content": "s"}, {"role": "user", "content": [
        {"type": "text", "text": "look"}, {"type": "image_url", "image_url": {"url": img}}]}]}).encode()
    shape = model_guard.prompt_shape(body)
    assert shape["pics"] == 1 and shape["c"]["talk"] < 500


def test_the_shape_holds_no_words_of_the_prompt():
    req, _ = _prompt_body()
    text = json.dumps(model_guard.prompt_shape(json.dumps(req).encode()))
    for word in ("notes one", "likes tea", "household", "Rules about", "hello there", "does a thing", "Gary"):
        assert word not in text
    assert "mcp_mail_send" in text                       # tool names are what it keeps


def test_the_mcp_servers_the_guard_knows_are_agent_runtimes():
    import re
    from pathlib import Path
    seen = re.findall(r'setdefault\("mcp_servers", \{\}\)\["([a-z_]+)"\]', (Path(model_guard.__file__).parent / "agent_runtime.py").read_text())
    assert set(seen) == set(model_guard.MCP_SERVERS)
    names = model_guard.MCP_SERVERS
    assert all(not names[j].startswith(names[i] + "_") for i in range(len(names)) for j in range(i))   # a longer name is tried first


def test_a_named_chat_is_logged_with_its_shape_and_a_test_request_is_not():
    up = serve(Upstream)
    lines = []
    g = serve(model_guard.make_handler(f"http://127.0.0.1:{up.server_address[1]}", connect_timeout=1, slots=1,
                                       test_agents=["Probe"], log=lambda line, **kw: lines.append(json.loads(line))))
    def chat(agent):
        req, _ = _prompt_body()
        req["messages"][0]["content"] = req["messages"][0]["content"].replace("Gary's agent", agent)
        req["stream"] = True
        conn = http.client.HTTPConnection("127.0.0.1", g.server_address[1], timeout=10)
        conn.request("POST", "/v1/chat/completions", body=json.dumps(req), headers={"Content-Type": "application/json"})
        conn.getresponse().read()
    try:
        chat("Gary's agent"); chat("Probe")
        for _ in range(50):
            if len(lines) == 2:
                break
            time.sleep(0.05)
        by = {l["agent"]: l for l in lines}
        assert by["Gary's agent"]["shape"]["msgs"] == 1 and by["Gary's agent"]["shape"]["c"]["memory"] > 0
        assert "shape" not in by["Probe"]
    finally:
        g.shutdown(); up.shutdown()
