"""Work that could not get the model is parked and done later, whatever the reason (11 Dec).

Until now only the AI computer being off was survived. Here: the model guard's second refusal (503 ``model_busy``:
held for a model test, or the line too long), the waiting list that parks it and a turn that timed out, the scheduled
jobs run again for it, the lists that name each reason for what it is, and an agent made before this, which must
behave exactly as it did. Made-up servers only."""
import asyncio
import datetime as dt
import importlib.util
import json
import sqlite3
import sys
import threading
import time
import types
from pathlib import Path

import pytest

from gateway import agent_chat, agent_runtime, model_guard, outage_rules, parked_work as pw, run_timeline, waiting_work as ww
from gateway.model_guard import PERSON, SCHEDULED, SPEAKER, TEST, Busy, Gate
from tests.unit.test_model_guard_test_kind import BENCH, Upstream, ask, call, named, serve, until

ROOT = Path(__file__).resolve().parents[2]
QUIET = lambda *a, **k: None                                          # noqa: E731


def load(path, name, monkeypatch=None, home=None):
    if monkeypatch is not None and home is not None:
        monkeypatch.setenv("HERMES_HOME", str(home))
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def parks(name, text="hello", **more):
    """A chat request of an agent made since 11 Dec: its instructions carry the mark."""
    body = named(name, text, **more)
    body["messages"][0]["content"] += f"\n\n{model_guard.PARKS_MARK}\n"
    return body


@pytest.fixture
def guard(tmp_path):
    Upstream.seen, Upstream.hold, Upstream.silent = [], None, None
    up = serve(Upstream)
    made, lines = {}, []

    def start(**kw):
        handler = model_guard.make_handler(f"http://127.0.0.1:{up.server_address[1]}", connect_timeout=1,
                                           log=lambda line, **k: lines.append(json.loads(line)),
                                           test_agents=[BENCH], test_yield=0.3, state_dir=str(tmp_path), **kw)
        made["g"] = serve(handler)
        return made["g"].server_address[1]
    start.lines = lines
    yield start
    for ev in (Upstream.hold, Upstream.silent):
        if ev is not None:
            ev.set()
    Upstream.hold = Upstream.silent = None
    if made.get("g"):
        made["g"].shutdown()
    up.shutdown()


def hold(port, says="14:00", seconds=600):
    return call(port, "POST", "/guard/hold", {"until": time.time() + seconds, "by": "test", "says": says})


# ── the guard: held for a model test ─────────────────────────────────────────────────────────

def test_during_a_hold_an_agent_that_parks_is_refused_at_once(guard):
    port = guard()
    hold(port)
    t0 = time.time()
    r = ask(port, parks("Alex's agent", "are you there")).getresponse()
    got = json.loads(r.read())["error"]
    assert r.status == 503 and time.time() - t0 < 1.0
    assert got["code"] == "model_busy" and got["type"] == "model_busy_testing" and got["reason"] == "testing"
    assert got["says"] == "14:00" and got["until"] > time.time() + 500
    assert got["message"] == "I can't answer right now: the model is being tested until 14:00. I'll answer when it's done."
    health = call(port)[1]
    assert Upstream.seen == [] and health["queue"]["waiting"] == 0             # nothing reached the model; nothing waits
    assert health["busy"]["reason"] == "testing" and health["busy"]["says"] == "14:00" and health["queue"]["refused"] == 1
    # logged under a name of its own, so nothing that adds up "chat" lines takes it for a reply
    assert [(l["event"], l["reason"], l["who"], l["agent"]) for l in guard.lines if l.get("event") == "chat_busy"] == \
        [("chat_busy", "testing", "person", "Alex's agent")]
    # a scheduled job of that agent: the same, at once
    job = parks("Alex's agent", "the weekly digest")
    job["messages"][0]["content"] += " " + model_guard.CRON_MARK.decode()
    r = ask(port, job).getresponse()
    assert r.status == 503 and json.loads(r.read())["error"]["reason"] == "testing"
    call(port, "DELETE", "/guard/hold")
    assert call(port)[1]["busy"] is None
    assert b"three" in ask(port, parks("Alex's agent", "are you there")).getresponse().read()      # over: answered as ever


def test_an_agent_made_before_this_waits_in_the_line_exactly_as_it_did(guard):
    """Its plugin would take an unknown 503 for an overloaded provider, ask three times more and tell the person to
    add a backup provider: worse than waiting. No mark in its instructions, no refusal."""
    port = guard(line_bound=0.3)
    hold(port)
    old = ask(port, named("Robin's agent", "are you there"))
    assert until(lambda: call(port)[1]["queue"]["waiting"] == 1)
    time.sleep(0.8)                                                            # well past the line's bound too
    health = call(port)[1]
    assert [(w["who"], w["agent"]) for w in health["queue"]["line"]] == [("person", "Robin's agent")] and health["queue"]["refused"] == 0
    call(port, "DELETE", "/guard/hold")
    assert b"three" in old.getresponse().read()                                # released: answered


def test_a_request_already_waiting_when_the_hold_begins_is_refused_then(guard):
    port = guard()
    Upstream.hold = threading.Event()
    first = ask(port, parks("Alex's agent", "a long one")).getresponse()
    assert first.read1(100) == b"data: one\n\n"                               # it has the model
    waiting = ask(port, parks("Pat's agent", "mine"))
    assert until(lambda: call(port)[1]["queue"]["waiting"] == 1)
    hold(port, "16:30")
    r = waiting.getresponse()
    assert r.status == 503 and "until 16:30" in json.loads(r.read())["error"]["message"]
    Upstream.hold.set()
    assert b"three" in first.read()                                            # a reply already being written ends whole


def test_the_house_speaker_and_the_test_and_a_sub_agent_are_never_refused_as_busy(guard):
    port = guard()
    hold(port)
    spoken = parks("Home", "what is on tomorrow")
    spoken["messages"][0]["content"] += f" Your answer is {model_guard.WARM_MARK}."
    r = ask(port, spoken).getresponse()
    assert r.status == 200 and "The model is being tested until 14:00." in r.read().decode()     # its spoken answer, at once
    assert b"three" in ask(port, parks(BENCH, "a check")).getresponse().read()                    # the test itself runs
    sub = ask(port, parks("Alex's agent", "a step", user="logos-sub:Alex's agent"))               # a child's request waits
    assert until(lambda: call(port)[1]["queue"]["waiting"] == 1)
    assert call(port)[1]["queue"]["line"][0]["who"] == "sub"
    call(port, "DELETE", "/guard/hold")
    assert b"three" in sub.getresponse().read()


def test_the_mark_counts_only_in_the_agents_instructions():
    assert model_guard.parks(json.dumps(parks("Alex")).encode()) is True
    assert model_guard.parks(json.dumps(named("Alex")).encode()) is False
    typed = named("Alex", f"what does {model_guard.PARKS_MARK} mean")        # the same words in what someone wrote
    assert model_guard.parks(json.dumps(typed).encode()) is False
    assert model_guard.parks(b"not json " + model_guard.PARKS_MARK.encode()) is False
    parts = {"messages": [{"role": "system", "content": [{"type": "text", "text": f"rules {model_guard.PARKS_MARK}"}]}]}
    assert model_guard.parks(json.dumps(parts).encode()) is True
    assert agent_runtime.PARKS_MARK == model_guard.PARKS_MARK                 # what `up` writes is what the guard reads


def test_up_writes_the_mark_with_the_plugins_and_nothing_else_does():
    src = (ROOT / "gateway/agent_runtime.py").read_text()
    put = src.index('soul = self.soul_text(agent).rstrip() + "\\n\\n" + PARKS_MARK')
    assert src.index("for plugin in LOGOS_PLUGINS:\n            for path in sorted(") < put      # the same `up`, after the plugins
    assert src.count("+ PARKS_MARK") == 1 and "PARKS_MARK" not in src[src.index("def soul_text"):src.index("MATRIX_EXPORTED")]   # that one use only
    for other in ("agent_rename.py", "agent_settings.py", "agent_settings_api.py"):
        assert "logos:parks" not in (ROOT / "gateway" / other).read_text()     # nothing writes it into a running agent


# ── the guard: the line too long ─────────────────────────────────────────────────────────────

def test_a_request_that_waited_the_bound_is_refused_and_one_that_cannot_park_waits_on():
    gate = Gate(1, lambda: 0, line_bound=0.4)
    first = gate.enter(10)[0]
    out = {}

    def go(name, prio, can):
        t0 = time.time()
        try:
            t = gate.enter(10, prio, parks=can)[0]
            out[name] = ("ran", time.time() - t0)
            gate.leave(t)
        except Busy as b:
            out[name] = (b.reason, time.time() - t0)
    threads = [threading.Thread(target=go, args=a, daemon=True) for a in
               [("message", PERSON, True), ("job", SCHEDULED, True), ("old agent", PERSON, False), ("test", TEST, True)]]
    for t in threads:
        t.start()
    time.sleep(1.2)
    assert out["message"][0] == "line" and 0.35 <= out["message"][1] < 1.0      # at the bound, not before
    assert out["job"][0] == "line" and "old agent" not in out and "test" not in out
    assert gate.view()["refused"] == 2 and gate.view()["waiting"] == 2
    gate.leave(first)
    for t in threads:
        t.join(3)
    assert out["old agent"][0] == "ran" and out["test"][0] == "ran"


def test_a_request_that_gets_the_model_inside_the_bound_is_not_refused():
    gate = Gate(1, lambda: 0, line_bound=5.0)
    first = gate.enter(10)[0]
    out = []
    t = threading.Thread(target=lambda: out.append(gate.enter(10, PERSON, parks=True)), daemon=True)
    t.start()
    time.sleep(0.3)
    gate.leave(first)
    t.join(3)
    assert out and out[0][1] >= 0.25 and gate.view()["refused"] == 0


def test_the_bound_is_well_inside_what_the_caller_gives_a_silent_request():
    """The model gateway gives up on a silent request after 15 minutes (the guard's own read timeout is the same 900 s):
    the refusal must always arrive first, with minutes to spare."""
    assert model_guard.LINE_BOUND == 600 and model_guard.LINE_BOUND <= 900 - 240
    assert model_guard.LINE_BOUND > model_guard.MAX_QUEUE_WAIT > model_guard.TEST_YIELD     # ordinary waits are not refused
    assert model_guard.LINE_FREE < model_guard.LINE_BOUND


def test_health_says_when_the_model_is_free_for_the_household_again(guard):
    port = guard(line_free=0.3, line_bound=0.9)
    assert call(port)[1]["busy"] is None
    Upstream.hold = threading.Event()
    first = ask(port, named("Robin's agent", "a long one")).getresponse()
    assert first.read1(100) == b"data: one\n\n"
    parked = ask(port, parks("Alex's agent", "mine"))
    assert until(lambda: (call(port)[1]["busy"] or {}).get("reason") == "line")          # something has waited too long
    r = parked.getresponse()                                                              # and at the bound it is refused
    got = json.loads(r.read())["error"]
    assert r.status == 503 and got["type"] == "model_busy_line" and got["reason"] == "line" and got["until"] is None
    assert got["message"] == "I can't answer right now: the model is busy. I'll answer when it's free."
    assert until(lambda: call(port)[1]["busy"] is None)                                   # the line is empty: free again
    Upstream.hold.set()
    first.read()


def test_the_safeties_of_a_hold_are_as_they_were():
    assert model_guard.HOLD_WATCHDOG == 120 and model_guard.HOLD_MAX == 12 * 3600 and model_guard.TEST_YIELD == 90


# ── the waiting list: the guard's refusal ────────────────────────────────────────────────────

@pytest.fixture
def wl(tmp_path, monkeypatch):
    (tmp_path / "logs").mkdir()
    mod = load(ROOT / "infra/agent-plugins/logos-waitlist/__init__.py", "logos_waitlist_busy", monkeypatch, tmp_path)
    mod._maybe.clear(); mod._said.clear(); mod.FAILED.clear()
    return mod


TESTING = ("HTTP 503: {'error': {'message': \"I can't answer right now: the model is being tested until 14:00. I'll answer "
           "when it's done.\", 'type': 'model_busy_testing', 'code': 'model_busy'}}")
LINE = "HTTP 503: I can't answer right now: the model is busy. I'll answer when it's free."


def test_busy_is_final_for_the_turn_with_its_own_plain_words(wl):
    body = json.loads(model_guard.busy_body("testing", 1_800_000_000.0, "14:00"))
    got = wl._classify(status_code=503, error_code="model_busy", error_message=body["error"]["message"], error_body=body)
    assert got == {"reason": "overloaded", "retryable": False, "should_fallback": False,
                   "message": "I can't answer right now: the model is being tested until 14:00. I'll answer when it's done."}
    got = wl._classify(status_code=503, error_body=json.loads(model_guard.busy_body("testing")))
    assert got["message"] == "I can't answer right now: the model is being tested. I'll answer when it's done."
    got = wl._classify(status_code=503, error_body=json.loads(model_guard.busy_body("line")))
    assert got["retryable"] is False and got["message"] == "I can't answer right now: the model is busy. I'll answer when it's free."
    assert wl._classify(status_code=503, error_code="model_busy")["message"] == wl.BUSY_REPLY     # the code alone
    assert wl._classify(status_code=500, error_code="model_busy") is None
    assert wl._classify(status_code=503, error_message="Service Unavailable") is None           # any other 503: hermes's own way


def test_the_plugins_words_are_the_guards_words(wl):
    assert wl.TESTING_REPLY.format(until="14:00") == model_guard.busy_said("testing", "14:00")
    assert wl.TESTING_REPLY_NO_TIME == model_guard.busy_said("testing") and wl.BUSY_REPLY == model_guard.busy_said("line")
    for text in (wl.TESTING_REPLY, wl.TESTING_REPLY_NO_TIME, wl.BUSY_REPLY, wl.NOTED_TESTING, wl.NOTED_BUSY, wl.EXPIRED_BUSY, wl.TIMEOUT_NOTE,
                 *(w for pair in wl.JOB_WHY.values() for w in pair)):
        low = text.lower()
        assert not any(j in low for j in ("503", "guard", "queue", "hermes", "provider", "retry", "llama", "gpu", "hold", "parked", "_"))
    # each reason is found again in its own words, and never taken for another
    assert wl.busy_reason(wl.TESTING_REPLY) == "testing" and wl.busy_reason(wl.BUSY_REPLY) == "busy" and wl.busy_reason(wl.OFF_REPLY) == ""
    assert not wl.is_off(wl.TESTING_REPLY) and not wl.off_failure(wl.BUSY_REPLY)
    assert wl.busy_until(TESTING) == "14:00" and wl.busy_until(LINE) == ""


def test_the_marks_are_the_same_everywhere_and_each_is_named_for_what_it_is(wl):
    lp = load(ROOT / "infra/agent-plugins/logos_parked.py", "logos_parked_marks")
    ra = load(ROOT / "infra/agent-jobs/rerun_after_outage.py", "rerun_marks")
    for mod in (lp, ra):
        assert (mod.OFF, mod.TESTING, mod.BUSY) == tuple(outage_rules.MARKS[k] for k in ("off", "testing", "busy"))
        assert mod.TIMEOUT == outage_rules.TIMEOUT and mod.NOT_TIMEOUT == outage_rules.NOT_TIMEOUT
    assert (wl.OFF_MARKS, wl.TESTING_MARKS, wl.BUSY_MARKS) == (lp.OFF, lp.TESTING, lp.BUSY)
    assert lp.WHYS == outage_rules.WHYS == pw.WHYS and set(ww.NEXT) == set(outage_rules.WHYS) == set(outage_rules.WORDS)
    samples = {"503 model_server_off": "off", TESTING: "testing", LINE: "busy", "HTTP 503: model_busy": "busy",
               "Request timed out.": "timeout", "ReadTimeout: timeout": "timeout", "idle for 3600s (limit 1800s)": "timeout",
               "Script timed out after 60s: x.py": "", "went round in circles": "", "HTTP 400: bad request": "",
               "Context size has been exceeded; the request timed out": "", "": ""}
    for text, why in samples.items():
        assert lp.failure_reason(text) == ra.failure_reason(text) == outage_rules.failure_reason(text) == why, text
    # the guard's own refusals are found by them
    assert outage_rules.failure_reason(model_guard.busy_body("testing", None, "14:00").decode()) == "testing"
    assert outage_rules.failure_reason(model_guard.busy_body("line").decode()) == "busy"
    assert outage_rules.failure_reason(model_guard.off_body().decode()) == "off"


def test_a_refused_conversation_is_parked_with_why_and_only_chats(wl):
    wl._on_error(session_id="s1", platform="matrix", status_code=503, error={"message": TESTING})
    wl._on_error(session_id="s1", platform="matrix", status_code=503, error={"message": TESTING})
    wl._on_error(session_id="s2", platform="matrix", status_code=503, error={"message": LINE})
    wl._on_error(session_id="s3", platform="cron", status_code=503, error={"message": TESTING})        # rerun_after_outage's
    wl._on_error(session_id="s4", platform="api_server", status_code=503, error={"message": TESTING})  # the web chat's own
    got = wl.load()
    assert {k: v.get("why") for k, v in got.items()} == {"s1": "testing", "s2": "busy"}
    assert set(got["s1"]) == {"platform", "since", "why"}                       # a session and times: never text
    assert wl.why(503, {"message": TESTING}) == "the model was being tested" and wl.why(503, {"message": LINE}) == "the model was busy"


def test_it_is_sent_again_only_when_the_guard_says_the_model_is_free(wl, monkeypatch):
    class R:
        def __init__(self, body):
            self.body = json.dumps(body).encode()

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self, *a):
            return self.body
    for health, free in (({"model_server_off": False}, True),                                  # a guard from before this
                         ({"model_server_off": False, "busy": None}, True),
                         ({"model_server_off": False, "busy": {"reason": "testing", "until": 1.0}}, False),
                         ({"model_server_off": False, "busy": {"reason": "line"}}, False),
                         ({"model_server_off": True, "busy": None}, False)):
        monkeypatch.setattr(wl.urllib.request, "urlopen", lambda url, timeout, h=health: R(h))
        assert wl.model_back("http://guard/guard/health") is free, health


class Gateway:
    def __init__(self, origins):
        self.origins, self._running_agents = origins, {}

    def _gateway_session_origin_for_id(self, sid):
        return self.origins.get(sid)


async def _nothing(*a):
    return False


def run(coro):
    return asyncio.run(coro)


def test_free_again_answers_them_oldest_first_and_an_old_one_gets_its_own_note(wl):
    now = 1_000_000.0
    wl.save({"new": {"platform": "matrix", "since": now - 60, "why": "busy"},
             "old": {"platform": "matrix", "since": now - 600, "why": "testing"},
             "stale": {"platform": "matrix", "since": now - 13 * 3600, "why": "testing"},
             "stale-off": {"platform": "matrix", "since": now - 14 * 3600}})
    sent, notes = [], []

    async def retry(g, origin):
        sent.append(origin)

    async def note(g, origin, text):
        notes.append((origin, text))
    done = run(wl.answer_waiting(Gateway({k: f"room-{k}" for k in ("new", "old", "stale", "stale-off")}), now, retry, note,
                                 _nothing, sleep=_nothing, failed=lambda sid: ""))
    assert dict(done) == {"stale-off": "too old", "stale": "too old", "old": "retried", "new": "retried"}
    assert sent == ["room-old", "room-new"]
    assert notes == [("room-stale-off", wl.EXPIRED_NOTE), ("room-stale", wl.EXPIRED_BUSY)] and wl.load() == {}


def test_refused_again_during_its_answer_it_waits_again_with_no_second_send(wl):
    now = 2_000_000.0
    wl.save({"s1": {"platform": "matrix", "since": now - 60, "why": "testing"}})
    sent = []

    async def retry(g, origin):
        sent.append(origin)
        wl._on_error(session_id="s1", platform="matrix", status_code=503, error={"message": LINE})
    done = run(wl.answer_waiting(Gateway({"s1": "room"}), now, retry, _nothing, _nothing, sleep=_nothing,
                                 failed=lambda sid: wl.WAS_BUSY))
    assert sent == ["room"] and done == [("s1", "off again")] and wl.load()["s1"]["why"] == "busy"


def _mixin(monkeypatch):
    class GatewayTurnPersistenceMixin:
        def _hmwa_add_failed_turn_notice(self, response, notice):
            return f"{response}\n\n{notice}" if response else notice
    fake = types.ModuleType("gateway.run_turn_persistence")
    fake.GatewayTurnPersistenceMixin = GatewayTurnPersistenceMixin
    monkeypatch.setitem(sys.modules, "gateway.run_turn_persistence", fake)
    return GatewayTurnPersistenceMixin()


HERMES = ("The provider is overloaded — it looks temporarily unavailable. Send /retry in a minute. To avoid this in "
          "future, add a backup provider with `hermes fallback add`.\n\nProvider said: ")
NOTICE = "Your request was not processed. Send it again if you still want me to carry it out."


def test_the_chat_shows_one_plain_line_not_hermess_own_words(wl, monkeypatch):
    runner = _mixin(monkeypatch)
    assert wl.patch_failed_turn_notice() is True
    for _ in range(3):                                   # a person's own agent: the full line under each message
        assert runner._hmwa_add_failed_turn_notice(HERMES + TESTING, NOTICE) == \
            "I can't answer right now: the model is being tested until 14:00. I'll answer when it's done."
    assert runner._hmwa_add_failed_turn_notice(HERMES + LINE, NOTICE) == "I can't answer right now: the model is busy. I'll answer when it's free."
    other = "The provider refused the request (400).\n\nProvider said: bad request"
    assert runner._hmwa_add_failed_turn_notice(other, NOTICE) == f"{other}\n\n{NOTICE}"          # anything else unchanged


def test_the_household_agent_says_it_once_then_one_short_line(wl, tmp_path, monkeypatch):
    """As when the AI computer is off: the explanation is not repeated under every message of the group."""
    (tmp_path / ".model_watch").write_text('{"off_since": null, "told": false}')     # model-watch runs here: the household agent
    now = 5_000_000.0
    assert wl.busy_line("testing", "14:00", now) == wl.TESTING_REPLY.format(until="14:00")
    assert wl.busy_line("testing", "14:00", now + 60) == wl.NOTED_TESTING == "Noted. I'll answer this when the model test is done."
    assert wl.busy_line("testing", "14:00", now + 7200) == wl.NOTED_TESTING
    assert wl.busy_line("testing", "18:00", now + 7300) == wl.TESTING_REPLY.format(until="18:00")    # another test: said in full
    assert wl.busy_line("busy", "", now) == wl.BUSY_REPLY and wl.busy_line("busy", "", now + 600) == wl.NOTED_BUSY
    assert wl.busy_line("busy", "", now + 3 * 3600) == wl.BUSY_REPLY                                  # long after: in full again
    assert wl._classify(status_code=503, error_code="model_busy")["message"] == wl.BUSY_REPLY        # the classifier keeps no count


def test_the_agent_is_told_why_at_its_next_turn(wl):
    wl._on_error(session_id="s1", platform="matrix", status_code=503, error={"message": TESTING})
    note = wl._note_for_next_turn(session_id="s1")["context"]
    assert "the model was being tested" in note and "without asking them to send it again" in note


# ── the waiting list: a turn that gave up waiting ────────────────────────────────────────────

TIMED_OUT = {"type": "APITimeoutError", "message": "Request timed out."}


def _state_db(path, rows):
    """rows: (session, role, display_kind, error, timestamp)."""
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE IF NOT EXISTS messages (id INTEGER PRIMARY KEY, session_id TEXT, role TEXT, content TEXT, "
                "display_kind TEXT, display_metadata TEXT, timestamp REAL)")
    for sid, role, kind, error, ts in rows:
        con.execute("INSERT INTO messages (session_id, role, content, display_kind, display_metadata, timestamp) "
                    "VALUES (?, ?, 'private text', ?, ?, ?)", (sid, role, kind, json.dumps({"error": error}) if error else None, ts))
    con.commit(); con.close()


def test_a_failed_call_alone_parks_nothing(wl):
    """hermes asks again by itself and often gets its answer: only a turn that ended as failed is parked."""
    wl._on_error(session_id="s1", platform="matrix", status_code=None, error=TIMED_OUT)
    assert wl.load() == {} and list(wl._maybe) == ["s1"]
    wl._forget_failure(session_id="s1")                   # the next attempt got an answer
    assert wl._maybe == {}
    wl._on_error(session_id="s2", platform="cron", status_code=None, error=TIMED_OUT)             # a job: the rerun script's
    wl._on_error(session_id="s3", platform="matrix", status_code=500, error={"message": "Context size has been exceeded"})
    wl._on_error(session_id="s4", platform="matrix", status_code=500, error={"message": "runaway repetition loop"})
    assert wl._maybe == {} and wl.load() == {}            # too long, or stuck repeating: it would only fail again


def test_a_turn_that_ended_as_too_slow_is_parked_and_the_person_told_once(wl, tmp_path):
    db = str(tmp_path / "state.db")
    wl.DB = db
    t = time.time()
    wl._on_error(session_id="s1", platform="matrix", status_code=None, error=TIMED_OUT)
    wl._on_error(session_id="s2", platform="matrix", status_code=502, error={"message": "upstream closed the connection"})
    wl._on_error(session_id="s3", platform="matrix", status_code=None, error=TIMED_OUT)
    wl._on_error(session_id="s5", platform="matrix", status_code=None, error=TIMED_OUT)
    _state_db(db, [("s1", "user", None, None, t - 900), ("s1", "assistant", "failed_turn", "Request timed out.", t + 1),
                   ("s2", "user", None, None, t - 60), ("s2", "assistant", "failed_turn", "upstream closed the connection", t + 1),
                   ("s3", "user", None, None, t - 900),                                        # its turn has not ended yet
                   ("s5", "user", None, None, t - 99999), ("s5", "assistant", "failed_turn", "Request timed out.", t - 9000)])  # an older turn's mark
    gw, notes = Gateway({"s1": "room-1", "s2": "room-2"}), []

    async def note(g, origin, text):
        notes.append((origin, text))

    async def running(g):
        return True
    assert run(wl.confirm(gw, t + 30, note, running)) == [] and wl.load() == {}                 # a turn runs: not looked at
    done = run(wl.confirm(gw, t + 30, note, _nothing))
    assert dict(done) == {"s1": "parked", "s2": "parked"}
    got = wl.load()
    assert {k: v["why"] for k, v in got.items()} == {"s1": "timeout", "s2": "timeout"}
    assert notes == [("room-1", wl.TIMEOUT_NOTE), ("room-2", wl.TIMEOUT_NOTE)]
    assert set(wl._maybe) == {"s3", "s5"}                                                       # still open: looked at again
    assert run(wl.confirm(gw, t + 60, note, _nothing)) == [] and len(notes) == 2                # said once
    assert run(wl.confirm(gw, t + wl.MAYBE_MAX + 60, note, _nothing)) == [] and wl._maybe == {}  # and forgotten in the end


def test_a_turn_that_ended_for_another_reason_is_not_parked_here(wl, tmp_path):
    db = str(tmp_path / "state.db")
    wl.DB = db
    t = time.time()
    for sid in ("stuck", "long", "off"):
        wl._maybe[sid] = {"platform": "matrix", "at": t}
    _state_db(db, [("stuck", "assistant", "failed_turn", "runaway repetition loop", t + 1),
                   ("long", "assistant", "failed_turn", "Context size has been exceeded", t + 1),
                   ("off", "assistant", "failed_turn", "HTTP 503: model_server_off", t + 1)])
    assert run(wl.confirm(Gateway({}), t + 30, _nothing, _nothing)) == [] and wl.load() == {} and wl._maybe == {}


def test_it_is_sent_again_once_and_not_if_someone_has_written_or_been_answered_since(wl):
    now = 3_000_000.0
    sent = []

    async def retry(g, origin):
        sent.append(origin)
    gw = Gateway({"s1": "room"})
    # the conversation no longer ends with the failed turn: the person wrote again, or the agent replied
    wl.save({"s1": {"platform": "matrix", "since": now - 60, "why": "timeout"}})
    assert run(wl.answer_waiting(gw, now, retry, _nothing, _nothing, sleep=_nothing, failed=lambda sid: "")) == [("s1", "answered since")]
    assert sent == [] and wl.load() == {}
    # it still does: sent once, and answered
    wl.save({"s1": {"platform": "matrix", "since": now - 60, "why": "timeout"}})
    causes = iter([wl.TOO_SLOW, ""])
    assert run(wl.answer_waiting(gw, now, retry, _nothing, _nothing, sleep=_nothing, failed=lambda sid: next(causes))) == [("s1", "retried")]
    assert sent == ["room"]
    # it fails again: one send, never the second try a message parked for "off" gets
    wl.save({"s1": {"platform": "matrix", "since": now - 60, "why": "timeout"}})
    assert run(wl.answer_waiting(gw, now, retry, _nothing, _nothing, sleep=_nothing, failed=lambda sid: wl.TOO_SLOW)) == \
        [("s1", f"failed: {wl.TOO_SLOW}")]
    assert sent == ["room", "room"] and wl.load() == {}
    assert len(wl._resent()["s1"]) == 2                                        # when it was re-sent: times, nothing else


def test_once_per_message_a_resent_one_that_fails_again_is_not_parked_again(wl, tmp_path):
    db = str(tmp_path / "state.db")
    wl.DB = db
    t = time.time()
    assert wl.may_resend("s1", t) is True                                      # never re-sent
    wl.mark_resent("s1", t)
    _state_db(db, [("s1", "user", None, None, t + 1), ("s1", "assistant", "failed_turn", "Request timed out.", t + 900)])
    assert wl.may_resend("s1", t + 901) is False                               # only the re-sent message since: not again
    wl._maybe["s1"] = {"platform": "matrix", "at": t + 890}
    notes = []

    async def note(g, origin, text):
        notes.append(text)
    assert run(wl.confirm(Gateway({"s1": "room"}), t + 950, note, _nothing)) == [("s1", "not again")]
    assert wl.load() == {} and notes == []                                     # no loop, and nothing promised
    # the person writes a new message, and that one times out: it gets its one re-send
    _state_db(db, [("s1", "user", None, None, t + 2000), ("s1", "assistant", "failed_turn", "Request timed out.", t + 2900)])
    assert wl.may_resend("s1", t + 2901) is True
    # a marker row hermes writes on the person's side is not a message of theirs
    wl.mark_resent("s2", t)
    _state_db(db, [("s2", "user", None, None, t + 1), ("s2", "user", "handoff", None, t + 2)])
    assert wl.may_resend("s2", t + 10) is False
    # never more than three in a day, whatever is written
    for n in (3000, 4000):
        wl.mark_resent("s1", t + n)
    _state_db(db, [("s1", "user", None, None, t + 4100), ("s1", "user", None, None, t + 4200)])
    assert wl.may_resend("s1", t + 4300) is False and wl.may_resend("s1", t + 4300 + 86400) is True
    # it cannot tell (no such file): not sent on a guess
    wl.DB = str(tmp_path / "missing.db")
    wl.mark_resent("s9", t)
    assert wl.may_resend("s9", t + 5) is False


def test_a_turn_resent_after_an_outage_that_then_times_out_is_not_sent_a_third_time(wl, tmp_path):
    """Parked for "off" it is sent, and once more if that fails (21 Nov). Its failed calls must not park it again."""
    db = str(tmp_path / "state.db")
    wl.DB = db
    now = time.time()
    wl.save({"s1": {"platform": "matrix", "since": now - 60}})
    sent = []

    async def retry(g, origin):
        sent.append(origin)
        wl._on_error(session_id="s1", platform="matrix", status_code=None, error=TIMED_OUT)
    done = run(wl.answer_waiting(Gateway({"s1": "room"}), now, retry, _nothing, _nothing, sleep=_nothing, failed=lambda sid: wl.TOO_SLOW))
    assert len(sent) == 2 and done == [("s1", f"failed: {wl.TOO_SLOW}")]
    _state_db(db, [("s1", "user", None, None, time.time() + 1), ("s1", "assistant", "failed_turn", "Request timed out.", time.time() + 2)])
    assert run(wl.confirm(Gateway({"s1": "room"}), time.time() + 30, _nothing, _nothing)) == [("s1", "not again")]
    assert wl.load() == {}


def test_nothing_of_a_message_is_read_or_kept(wl, tmp_path):
    db = str(tmp_path / "state.db")
    wl.DB = db
    t = time.time()
    _state_db(db, [("s1", "user", None, None, t - 5), ("s1", "assistant", "failed_turn", "Request timed out.", t + 1)])
    wl._on_error(session_id="s1", platform="matrix", status_code=None, error=TIMED_OUT)
    run(wl.confirm(Gateway({}), t + 30, _nothing, _nothing))
    wl.mark_resent("s1", t)
    kept = "".join(p.read_text() for p in tmp_path.rglob("*") if p.is_file() and p.suffix != ".db")
    assert "private text" not in kept and "s1" in kept
    src = (ROOT / "infra/agent-plugins/logos-waitlist/__init__.py").read_text()
    assert "SELECT content" not in src and ", content" not in src              # only roles, marks, times and counts


# ── scheduled jobs ───────────────────────────────────────────────────────────────────────────

def _job(jid, name, at, detail, status="error", **more):
    return {"id": jid, "name": name, "last_status": status, "last_failure": {"at": at, "detail": detail}, **more}


def test_jobs_that_could_not_get_the_model_run_again_by_the_same_rules():
    ra = load(ROOT / "infra/agent-jobs/rerun_after_outage.py", "rerun_busy")
    noon = dt.datetime.now().astimezone().replace(hour=12, minute=0, second=0, microsecond=0)
    at, yesterday = (noon - dt.timedelta(hours=1)).isoformat(), (noon - dt.timedelta(days=1)).isoformat()
    idle = "RuntimeError: job stalled: idle for 4210s (limit 1800s)"
    jobs = [_job("a1", "weekly-digest", at, TESTING), _job("a2", "daily-question", at, LINE), _job("a3", "plan-kinds", at, idle),
            _job("a4", "mail-calendar", at, "APITimeoutError: Request timed out."),
            _job("b1", "morning-briefing", at, TESTING), _job("b2", "noticeboard-check", at, LINE), _job("b3", "noticeboard-urgent", at, idle),
            _job("c1", "consolidate", at, TESTING), _job("d1", "weekly-digest", yesterday, TESTING),
            _job("e1", "script-only", at, TESTING, no_agent=True), _job("e2", "fine-again", at, TESTING, status="ok"),
            _job("f1", "own-script", at, "Script timed out after 120s: /opt/data/scripts/x.py"),
            _job("f2", "stopped", at, "Stopped by Logos: went round in circles"), _job("f3", "other", at, "HTTP 400: bad request")]
    assert [j for j, _ in ra.due(jobs, noon, set())] == ["a1", "a2", "a3", "a4"]           # after 09:00: not the nightly tidy
    assert [j for j, _ in ra.due(jobs, noon.replace(hour=8), set())] == ["a1", "a2", "a3", "a4", "c1"]
    done = {f"a1 {at}", f"a3 {at}"}
    assert [j for j, _ in ra.due(jobs, noon, done)] == ["a2", "a4"]                        # once
    # a job that timed out again after its one rerun that day is left for its next scheduled time
    later = (noon + dt.timedelta(hours=2)).isoformat()
    again = [_job("a3", "plan-kinds", later, idle), _job("a1", "weekly-digest", later, TESTING)]
    stamps = done | {ra.once_key("a3", noon.date().isoformat())}
    assert [j for j, _ in ra.due(again, noon + dt.timedelta(hours=3), stamps)] == ["a1"]     # refused again: parked again
    assert ra.NOT_QUEUED == tuple(outage_rules.RULES["not_queued"]) and ra.UNTIL == {"consolidate": 9} and ra.DAYS == {}


def test_a_rerun_waits_for_a_free_model_and_stamps_a_timeout_for_the_day(tmp_path, monkeypatch):
    ra = load(ROOT / "infra/agent-jobs/rerun_after_outage.py", "rerun_run")
    home = tmp_path / "home"
    (home / "cron").mkdir(parents=True)
    now = dt.datetime.now().astimezone()
    at = now.isoformat()
    (home / "cron" / "jobs.json").write_text(json.dumps({"jobs": [
        _job("a1", "weekly-digest", at, LINE), _job("a3", "plan-kinds", at, "Request timed out.")]}))
    (home / ".env").write_text("LOGOS_MODEL_HEALTH_URL=http://guard.invalid/guard/health\n")
    ran, health = [], {"model_server_off": False, "busy": {"reason": "testing", "until": 1.0, "says": "14:00"}}

    class R:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self, *a):
            return json.dumps(health).encode()
    monkeypatch.setattr(ra, "HOME", str(home))
    monkeypatch.setattr(ra, "DONE", str(home / ".rerun_after_outage"))
    monkeypatch.setattr(ra.urllib.request, "urlopen", lambda url, timeout: R())
    monkeypatch.setattr(ra.subprocess, "run", lambda argv, **k: ran.append(argv[:4]))
    if now.hour < 23 or now.minute < 55:
        ra.rerun()
        assert ran == []                                                        # the model is being tested: not yet
        health["busy"] = {"reason": "line", "waited_s": 300}
        ra.rerun()
        assert ran == []                                                        # the line is long: not yet
        health["busy"] = None
        ra.rerun()
        assert ran == [["hermes", "cron", "run", "a1"], ["hermes", "cron", "run", "a3"]]
        stamps = (home / ".rerun_after_outage").read_text().splitlines()
        assert stamps == [f"a1 {at}", f"a3 {at}", f"a3 timeout {now.date().isoformat()}"]
        ra.rerun()
        assert len(ran) == 2                                                    # once


def _cron(monkeypatch):
    fake = types.ModuleType("cron.scheduler")
    fake._summarize_cron_failure_for_delivery = lambda job, error: f"⚠️ Cron '{job['name']}' failed: overloaded"
    monkeypatch.setitem(sys.modules, "cron", types.ModuleType("cron"))
    monkeypatch.setitem(sys.modules, "cron.scheduler", fake)
    return fake


def test_the_chat_line_for_such_a_job_says_it_is_queued_until_the_model_is_free(wl, tmp_path, monkeypatch):
    fake = _cron(monkeypatch)
    assert wl.patch_cron_failure_notice() is True
    say = fake._summarize_cron_failure_for_delivery
    assert say({"name": "daily-question"}, "RuntimeError: " + TESTING) == \
        "⏸️ 'daily-question' is queued: the model is being tested. It will run as soon as the test is done today; nothing to do."
    assert say({"name": "daily-question"}, "RuntimeError: " + LINE) == \
        "⏸️ 'daily-question' is queued: the model is busy. It will run as soon as it's free today; nothing to do."
    assert say({"name": "weekly-digest", "id": "w1"}, "APITimeoutError: Request timed out.") == \
        "⏸️ 'weekly-digest' is queued: the model took too long. It will run as soon as it's free today; nothing to do."
    assert say({"name": "morning-briefing"}, TESTING) == \
        "⏸️ 'morning-briefing' didn't run: the model is being tested. It will run again at its next scheduled time."
    assert "(if that's before 09:00), otherwise tonight" in say({"name": "consolidate"}, LINE)
    for line in (say({"name": "x"}, TESTING), say({"name": "x"}, LINE), say({"name": "x"}, "Request timed out.")):
        assert "hermes" not in line and "backup" not in line and "provider" not in line
    assert say({"name": "x", "no_agent": True}, TESTING).startswith("⚠️")                     # a script: never the model's doing
    assert say({"name": "x"}, "Script timed out after 60s: x.py").startswith("⚠️")
    assert say({"name": "x"}, "HTTP 400: bad request").startswith("⚠️")                        # anything else unchanged
    # timed out again after today's one rerun: it is not queued, so it does not say so
    lp = load(ROOT / "infra/agent-plugins/logos_parked.py", "logos_parked_once")
    (tmp_path / ".rerun_after_outage").write_text(lp.once_key("w1", time.strftime("%Y-%m-%d")) + "\n")
    assert say({"name": "weekly-digest", "id": "w1"}, "APITimeoutError: Request timed out.").startswith("⚠️")
    assert say({"name": "weekly-digest", "id": "w1"}, TESTING).startswith("⏸️")               # refused is still queued


# ── an agent made before this ────────────────────────────────────────────────────────────────

OLD_CLASSIFY = '''
def _classify(status_code=None, error_code="", error_message="", error_body=None, **_):
    if status_code == 503 and is_off(error_code, error_message, json.dumps(error_body or {})):
        return {"reason": "overloaded", "retryable": False, "should_fallback": False, "message": off_reply()}
    return None
'''


def test_what_an_old_plugin_would_do_with_the_new_refusal_is_why_it_never_gets_it():
    """The plugin as it was on 10 Dec declines any 503 that is not ``model_server_off``, so hermes treats it as an
    overloaded provider (asks again, then "add a backup provider"), and does not park the conversation. So the guard
    must not send it one: an agent without the mark waits in the line (tested above, over HTTP)."""
    scope = {"json": json, "is_off": lambda *t: any("model_server_off" in str(x or "") for x in t), "off_reply": lambda: "off"}
    exec(OLD_CLASSIFY, scope)
    body = json.loads(model_guard.busy_body("testing", None, "14:00"))
    assert scope["_classify"](status_code=503, error_code="model_busy", error_message=body["error"]["message"], error_body=body) is None
    assert scope["_classify"](status_code=503, error_body=json.loads(model_guard.off_body())) is not None
    # and the old plugin's health check still reads a new guard's answer: `busy` is one more key, nothing it reads changed
    assert json.loads(json.dumps({"model_server_off": False, "busy": {"reason": "testing"}})).get("model_server_off", True) is False


def test_a_new_agent_with_an_old_guard_is_as_before(wl):
    assert wl._classify(status_code=503, error_code="model_server_off")["message"] == wl.OFF_REPLY
    wl._on_error(session_id="s1", platform="matrix", status_code=503, error={"message": "HTTP 503: model_server_off"})
    assert wl.load()["s1"] == {"platform": "matrix", "since": wl.load()["s1"]["since"]}       # no `why`: the file as it was


# ── the one list, and the pages ──────────────────────────────────────────────────────────────

def _home(tmp_path, waiting=None, jobs=None, rerun=""):
    home = tmp_path / "home"
    (home / "cron").mkdir(parents=True, exist_ok=True)
    (home / "waitlist.json").write_text(json.dumps(waiting or {}))
    (home / "cron" / "jobs.json").write_text(json.dumps({"jobs": jobs or []}))
    (home / ".rerun_after_outage").write_text(rerun)
    return str(home)


def test_an_agent_tells_logos_why_each_item_is_parked(tmp_path):
    lp = load(ROOT / "infra/agent-plugins/logos_parked.py", "logos_parked_why")
    ra = load(ROOT / "infra/agent-jobs/rerun_after_outage.py", "rerun_why")
    noon = dt.datetime.now().astimezone().replace(hour=12, minute=0, second=0, microsecond=0)
    at = (noon - dt.timedelta(minutes=30)).isoformat()
    jobs = [_job("a1", "weekly-digest", at, TESTING), _job("a2", "daily-question", at, "503 model_server_off"),
            _job("a3", "plan-kinds", at, "Request timed out."), _job("a4", "mail-calendar", at, "Request timed out."),
            _job("n1", "noticeboard-check", at, LINE), _job("b1", "morning-briefing", at, TESTING)]
    rerun = lp.once_key("a4", noon.date().isoformat()) + "\n"
    home = _home(tmp_path, {"s-off": {"platform": "matrix", "since": noon.timestamp() - 600},
                            "s-test": {"platform": "matrix", "since": noon.timestamp() - 500, "why": "testing"},
                            "s-slow": {"platform": "matrix", "since": noon.timestamp() - 400, "why": "timeout"},
                            "s-odd": {"platform": "matrix", "since": noon.timestamp() - 300, "why": "SECRET words"}}, jobs, rerun)
    got = lp.snapshot(home, noon.timestamp(), "salt")
    by = {(i["kind"], i.get("name") or round(noon.timestamp() - i["since"])): i.get("why") for i in got}
    assert by == {("message", 600): None, ("message", 500): "testing", ("message", 400): "timeout", ("message", 300): None,
                  ("job", "weekly-digest"): "testing", ("job", "daily-question"): None, ("job", "plan-kinds"): "timeout",
                  ("noticeboard", "noticeboard-check"): "busy"}
    assert "SECRET" not in json.dumps(got)
    # "off" is not sent at all: a report of that alone is byte for byte what it was before
    assert all(set(i) <= {"kind", "key", "place", "name", "since", "until", "why"} for i in got)
    # the snapshot and the rerun script agree on which jobs wait
    due = {j for j, _ in ra.due(jobs, noon, set(rerun.splitlines()))}
    told = {j["id"] for j in jobs for i in got if i["kind"] == "job" and i["key"] == lp._key("salt", "j", f"{j['id']} {at}")}
    assert due == told == {"a1", "a2", "a3"}
    assert lp.free({"model_server_off": False}) and not lp.free({"model_server_off": False, "busy": {"reason": "line"}})
    assert not lp.free({"model_server_off": True}) and not lp.free(None) and not lp.free({})


def test_logos_keeps_why_and_the_models_page_says_it(tmp_path):
    now = time.time()
    base = {"since": now - 60, "until": now + 3600}
    items = [{"kind": "message", "key": "a" * 16, "place": "matrix", **base},
             {"kind": "message", "key": "b" * 16, "place": "matrix", "why": "testing", **base},
             {"kind": "message", "key": "c" * 16, "place": "matrix", "why": "timeout", **base},
             {"kind": "job", "key": "d" * 16, "name": "weekly-digest", "why": "busy", "since": now - 60, "until": None},
             {"kind": "noticeboard", "key": "e" * 16, "name": "noticeboard-check", "why": "testing", "since": now - 60, "until": None}]
    s = pw.Store(tmp_path)
    assert s.accept("alex", 1, pw.clean(items, now), now) == "kept"
    rows = {r["key"][0]: r for r in s.rows(now)}
    assert {k: r["why"] for k, r in rows.items()} == {"a": "off", "b": "testing", "c": "timeout", "d": "busy", "e": "testing"}
    shown = {r["what"] + "/" + r["why"]: r["next"] for r in ww.told(s.rows(now), now)}
    assert shown == {"a message in Matrix/off": "when the AI computer is back",
                     "a message in Matrix/testing": "when the model test is done",
                     "a message in Matrix/timeout": "once more, when the model is free",
                     "weekly-digest/busy": "when the model is free",
                     "a noticeboard check/testing": "within 30 minutes, by itself"}
    for bad in ("x", "", None, 3, "SECRET words"):
        with pytest.raises(pw.Refused):
            pw.clean([{**items[0], "why": bad}], now)
    assert s.accept("alex", 2, pw.clean([{**items[1], "why": "busy"}], now), now) == "kept"     # the reason changed: kept anew
    assert [r["why"] for r in s.rows(now)] == ["busy"]


def test_a_store_from_before_this_gains_the_column_and_keeps_its_rows(tmp_path):
    con = sqlite3.connect(tmp_path / pw.DB_FILE)
    con.execute("CREATE TABLE parked (agent TEXT NOT NULL, key TEXT NOT NULL, kind TEXT NOT NULL, label TEXT NOT NULL, "
                "since REAL NOT NULL, until REAL, PRIMARY KEY (agent, key))")
    con.execute("CREATE TABLE reporters (agent TEXT PRIMARY KEY, seq INTEGER NOT NULL, reported_at REAL NOT NULL)")
    now = time.time()
    con.execute("INSERT INTO parked VALUES ('alex', 'aaaaaaaaaaaaaaaa', 'message', 'matrix', ?, ?)", (now - 60, now + 3600))
    con.execute("INSERT INTO reporters VALUES ('alex', 1, ?)", (now,))
    con.commit(); con.close()
    s = pw.Store(tmp_path)
    assert [(r["agent"], r["why"]) for r in s.rows(now)] == [("alex", "off")]
    pw.Store(tmp_path)                                                          # opened again: nothing to add twice


def test_the_old_read_of_an_agent_that_never_reported_names_the_reason_too():
    noon = dt.datetime.now().astimezone().replace(hour=12, minute=0, second=0, microsecond=0)
    now, failed = noon.timestamp(), (noon - dt.timedelta(minutes=30)).isoformat()
    raw = {"waiting": [["matrix", now - 600, "testing"], ["matrix", now - 500], ["matrix", now - 400, "nonsense"]],
           "jobs": {"a1": {"name": "weekly-digest", "last_status": "error", "failed_at": failed, "failed_off": False, "failed_why": "busy"},
                    "a2": {"name": "plan-kinds", "last_status": "error", "failed_at": failed, "failed_off": True}},
           "rerun": []}
    rows = ww.items("Robin's agent", raw, now)
    assert [(r["what"], r["why"], r["next"]) for r in rows] == [
        ("a message in Matrix", "testing", "when the model test is done"), ("a message in Matrix", "off", "when the AI computer is back"),
        ("a message in Matrix", "off", "when the AI computer is back"),
        ("weekly-digest", "busy", "when the model is free, today"), ("plan-kinds", "off", "when the AI computer is back, today")]


def test_the_activity_page_names_each_reason_and_shows_what_is_parked_as_queued():
    assert run_timeline.OFF_WHY == {1: "ai_off", 2: "ai_testing", 3: "ai_busy"}
    now = 1_000_000.0
    msgs = lambda off: [["user", now - 100, 1, 0, "", 0, []], ["assistant", now - 90, 1, 0, "", off, []]]    # noqa: E731
    assert [t["why"] for off in (1, 2, 3) for t in run_timeline.turns(msgs(off), now)] == ["ai_off", "ai_testing", "ai_busy"]
    raw = {"sessions": {"s1": {"source": "matrix", "who": "alex"}, "s2": {"source": "matrix", "who": "alex"}},
           "messages": {"s1": msgs(2), "s2": msgs(3)}, "waiting": ["s1"], "jobs": {}, "executions": [], "rerun": []}
    by = {r["sid"]: (r["outcome"], r["why"]) for r in run_timeline.build(raw, now)["runs"]}
    assert by == {"s1": ("queued", "ai_testing"), "s2": ("failed", "ai_busy")}              # s2 is no longer on the list
    # a job: failed for the model being tested, and run again by itself
    noon = dt.datetime.now().astimezone().replace(hour=12, minute=0, second=0, microsecond=0)
    at = noon - dt.timedelta(minutes=30)
    jobs = {"j1": {"name": "weekly-digest", "no_agent": False, "last_status": "error", "failed_at": at.isoformat(), "failed_off": False, "failed_why": "testing"},
            "j2": {"name": "plan-kinds", "no_agent": False, "last_status": "error", "failed_at": at.isoformat(), "failed_off": False, "failed_why": "timeout"},
            "j3": {"name": "other", "no_agent": False, "last_status": "error", "failed_at": at.isoformat(), "failed_off": False, "failed_why": ""}}
    raw = {"sessions": {}, "messages": {}, "waiting": [], "jobs": jobs, "rerun": [],
           "executions": [["j1", "failed", at.timestamp(), at.timestamp() + 5, 2, ""], ["j2", "failed", at.timestamp(), at.timestamp() + 5, 0, ""],
                          ["j3", "failed", at.timestamp(), at.timestamp() + 5, 0, ""]]}
    by = {r["job"]: (r["outcome"], r["why"]) for r in run_timeline.build(raw, noon.timestamp())["runs"]}
    assert by == {"j1": ("queued", "ai_testing"), "j2": ("queued", ""), "j3": ("failed", "")}
    from gateway import failure_digest
    assert "1 job failed because the model was being tested" in tuple(failure_digest.LINES["job.failed.ai_testing"])
    assert "{n} replies failed because the model was busy" in tuple(failure_digest.LINES["chat.failed.ai_busy"])


def test_the_reader_tells_the_reasons_apart_without_a_word_of_the_failure(tmp_path):
    import subprocess
    home = tmp_path / "data"
    (home / "cron").mkdir(parents=True)
    (home / "cron" / "jobs.json").write_text(json.dumps({"jobs": [
        {"id": "a1", "name": "weekly-digest", "last_status": "error", "last_failure": {"at": "2026-12-11T10:00:00+00:00", "detail": TESTING + " SECRET"}},
        {"id": "a2", "name": "plan-kinds", "last_status": "error", "last_failure": {"at": "2026-12-11T10:00:00+00:00", "detail": "Request timed out. SECRET"}},
        {"id": "a3", "name": "other", "last_status": "error", "last_failure": {"at": "2026-12-11T10:00:00+00:00", "detail": "HTTP 400 SECRET"}}]}))
    (home / "waitlist.json").write_text(json.dumps({"sess-1": {"platform": "matrix", "since": 5.0, "why": "timeout"}}))
    out = subprocess.run([sys.executable, "-c", ww.READER.replace('H = "/opt/data"', f"H = {str(home)!r}")], capture_output=True, text=True).stdout
    got = ww.parse(out)
    assert "SECRET" not in out and got["waiting"] == [["matrix", 5.0, "timeout"]]
    assert {k: v["failed_why"] for k, v in got["jobs"].items()} == {"a1": "testing", "a2": "timeout"}
    out = subprocess.run([sys.executable, "-c", run_timeline.READER, "0"], capture_output=True, text=True, env={"HERMES_HOME": str(home)}).stdout
    got = run_timeline.parse(out)
    assert "SECRET" not in out and {k: v["failed_why"] for k, v in got["jobs"].items()} == {"a1": "testing", "a2": "timeout", "a3": ""}


def test_the_weeks_figures_count_a_refusal_as_busy_not_as_off():
    from gateway import model_stats
    assert "model_busy" in model_stats.FAILS and "model_off" in model_stats.FAILS


# ── the web chat ─────────────────────────────────────────────────────────────────────────────

def test_the_web_chat_is_told_to_keep_the_message_until_the_model_is_free():
    held = agent_chat.busy_event("testing", 1_800_000_000.0)
    assert held["type"] == "error" and held["error_type"] == "model_busy" and held["reason"] == "testing" and held["until"] == 1_800_000_000.0
    assert agent_chat.busy_event("busy")["reason"] == "busy" and agent_chat.busy_event("busy")["until"] is None

    class Ev:
        def __init__(self, type_, error):
            self.type, self.event, self.error, self.terminal, self.raw, self.text = type_, type_, error, True, {}, ""
    state = agent_chat.TurnState(model="m")
    for error, want in ((TESTING, ("model_busy", "testing")), (LINE, ("model_busy", "busy")), ("boom", ("run_failed", None))):
        got = agent_chat.translate(Ev("run_failed", error), state)[0]
        assert (got["error_type"], got.get("reason")) == want
    js = (ROOT / "gateway/ui/chat.js").read_text()
    assert "d.error_type === 'model_busy'" in js and "s.model_up === true && !s.testing_until && !s.busy" in js


def test_the_page_asks_whether_the_model_is_free_before_it_sends_a_kept_message(monkeypatch):
    from gateway import dashboard_api, metrics, model_gateway
    health = {"model_server_off": False, "queue": {}, "hold": {"until": time.time() + 900, "by": "test", "says": "14:00"},
              "busy": {"reason": "testing", "until": time.time() + 900, "says": "14:00"}}
    rt = type("Rt", (), {})()
    rt.runner = type("R", (), {"http": staticmethod(lambda url, timeout=3: json.dumps(health).encode())})()
    monkeypatch.setattr(model_gateway, "ModelGateway", lambda r: type("G", (), {"bind_address": lambda self: "127.0.0.1"})())
    monkeypatch.setattr(agent_chat, "runtime_of", lambda backend: rt)
    monkeypatch.setattr(dashboard_api, "TESTING_CHECK_SECONDS", 0)

    async def ask_all():
        out = []
        app = {}
        out.append((await dashboard_api.testing_until(app), await dashboard_api.model_busy(app)))
        health.update(hold=None, busy={"reason": "line", "waited_s": 300})
        await asyncio.sleep(0.01)
        out.append((await dashboard_api.testing_until(app), await dashboard_api.model_busy(app)))
        health.update(busy=None)
        await asyncio.sleep(0.01)
        out.append((await dashboard_api.testing_until(app), await dashboard_api.model_busy(app)))
        return out
    got = asyncio.run(ask_all())
    assert got[0][0] > time.time() and got[0][1] == "testing"
    assert got[1] == (None, "line") and got[2] == (None, "")
    assert asyncio.run(metrics.guard_health(rt))["busy"] is None
