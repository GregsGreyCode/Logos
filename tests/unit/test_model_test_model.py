"""Whose a request with no name on it is (11 Dec): the model test says which model it is running, with its hold
(``/guard/hold`` ``model``) or, when it gives way, for a candidate (``/guard/test-model``); a chat request that names
no agent, is not the house speaker's and asks for exactly that model is the test's (gateway/model_guard.py
TEST_MODEL_PATH). The bench agent's own side calls carry no name: held with the household's, they made a check of
193 s take 641 s. Made-up servers only."""
import datetime as dt
import json
import sys
import threading
import time

from gateway import model_gateway, model_guard, testing_ground as tg
from tests.unit.test_model_guard_test_kind import BENCH, Upstream, ask, call, named, until
from tests.unit.test_model_hold import BIG, CUR, SPOKEN, Clocks, HoldRuntime, _script, alone, guard    # noqa: F401


def rows_after(port, n):
    """The guard's "recent" rows once there are n: a request's row is written just after its reply has gone, so a
    reply read in full does not mean its row is there yet (13 Dec: CI read the rows a moment too early)."""
    return until(lambda: len(call(port)[1]["recent"]) >= n and call(port)[1]["recent"]) or call(port)[1]["recent"]

SIDE = {"stream": True, "messages": [{"role": "system", "content": "Say whether this command is safe to run."},
                                     {"role": "user", "content": "ls"}]}          # no "In Logos you are called"


def side(model, text="ls"):
    return {**SIDE, "model": model, "messages": [SIDE["messages"][0], {"role": "user", "content": text}]}


def parking(name, model=CUR):
    return {"model": model, "stream": True, "messages": [
        {"role": "system", "content": f"In Logos you are called **{name}**: in the chat. {model_guard.PARKS_MARK}"},
        {"role": "user", "content": "hello"}]}


def hold_on(port, model=None, **more):
    return call(port, "POST", "/guard/hold", {"until": time.time() + 600, "by": "test", "says": "14:00",
                                              **({"model": model} if model is not None else {}), **more})


def asked(port):
    return [(s["model"], s["messages"][1]["content"]) for path, s in Upstream.seen if path != "closed"]


# ── the model id, in one form ────────────────────────────────────────────────────────────────

def test_a_model_id_is_compared_as_the_model_server_names_it():
    assert model_guard.LOCAL_PREFIX == model_gateway.LOCAL_PROVIDER + "/"       # the gateway's own name for the provider
    plain = model_guard.plain_model
    assert plain("lm-studio/example/model-a") == plain("example/model-a") == plain(" example/model-a ") == "example/model-a"
    assert plain("other/example/model-a") == "other/example/model-a"            # only the local provider's name comes off
    assert plain("example/model-a") != plain("example/model-ab") and plain("model-a") != plain("example/model-a")
    assert plain(None) == plain("") == plain(7) == plain({"a": 1}) == ""


# ── kept with the hold ───────────────────────────────────────────────────────────────────────

def test_the_hold_keeps_the_model_the_test_is_running(tmp_path):
    c = Clocks()
    h = c.hold(folder=str(tmp_path))
    assert "model" not in h.set(c.at + 3600, "test", "14:00") and h.model() == ""       # not said yet: as before
    assert h.set(c.at + 3600, "test", "14:00", "lm-studio/" + BIG)["model"] == BIG and h.model() == BIG
    c.at += 60
    assert h.set(c.at + 3540, "test", "14:00")["model"] == BIG        # said again without it: as it was
    assert c.hold(folder=str(tmp_path)).model() == BIG                # kept over a restart of the guard
    assert h.set(c.at + 3540, "test", "14:00", CUR)["model"] == CUR   # the test turned to another model
    assert c.hold(folder=str(tmp_path)).model() == CUR
    assert "model" not in h.set(c.at + 3540, "test", "14:00", "") and h.model() == ""
    h.set(c.at + 3540, "test", "14:00", BIG)
    c.at += 121                                                       # the watchdog: gone with the hold
    assert h.model() == "" and h.view() is None
    h.set(c.at + 3600, "test", "14:00", BIG)
    assert h.release() and h.model() == ""
    assert "model" not in h.set(c.at + 3600)                          # a new hold does not inherit the last one's
    c.at += 3601
    assert h.model() == ""                                            # its time came


def test_what_a_test_that_gives_way_said_is_forgotten_after_two_minutes():
    c = Clocks()
    t = model_guard.TestModel(clock=c.clock)
    assert t.get() == "" and t.set("lm-studio/" + BIG) == BIG
    c.at += 119
    assert t.get() == BIG
    c.at += 2
    assert t.get() == ""
    t.set(BIG)
    for _ in range(5):                                                # said again every minute: kept
        c.at += 60
        assert t.set(BIG) == BIG
    assert t.set("") == "" and t.get() == "" and t.set(None) == ""
    assert model_guard.TEST_MODEL_KEEP == 120.0


# ── while the model is held ──────────────────────────────────────────────────────────────────

def test_held_an_unnamed_request_for_the_tests_model_runs_and_any_other_waits(guard):
    port = guard()
    assert hold_on(port, BIG)[1]["hold"]["model"] == BIG
    assert call(port)[1]["test_model"] == BIG
    r = ask(port, side(BIG, "one")).getresponse()                     # the bench agent's own side call
    assert r.status == 200 and b"three" in r.read()
    assert b"three" in ask(port, side("lm-studio/" + BIG, "two")).getresponse().read()      # with the provider first: the same
    other = ask(port, side(CUR, "household"))                         # no name, another model: the household's, held
    longer = ask(port, side(BIG + "-large", "near"))                  # nearly the same id is not the same
    assert until(lambda: call(port)[1]["queue"]["waiting"] == 2)
    time.sleep(0.4)
    health = call(port)[1]
    assert [w["who"] for w in health["queue"]["line"]] == ["person", "person"]
    assert [(r["who"], r.get("m")) for r in rows_after(port, 2)] == [("test", BIG), ("test", "lm-studio/" + BIG)]
    assert [m for m, _ in asked(port)] == [BIG, "lm-studio/" + BIG]   # passed on as sent
    # the test turns to the household's own model: its side calls pass now, and the candidate's no longer do
    assert hold_on(port, "lm-studio/" + CUR)[1]["hold"]["model"] == CUR
    assert b"three" in ask(port, side(CUR, "its side call")).getresponse().read()
    late = ask(port, side(BIG, "late"))
    assert until(lambda: call(port)[1]["queue"]["waiting"] == 3)      # (one that was already waiting stays what it was)
    assert call(port, "DELETE", "/guard/hold")[1]["released"] is True
    for c in (other, longer, late):
        assert b"three" in c.getresponse().read()                     # released: answered, as a person's
    assert until(lambda: len(call(port)[1]["recent"]) == 6)            # a row is written just after its answer goes
    health = call(port)[1]
    assert sorted(r["who"] for r in health["recent"]) == ["person", "person", "person", "test", "test", "test"]
    assert health["test_model"] is None


def test_held_a_named_household_agent_is_refused_and_the_speaker_told_whatever_model_they_ask_for(guard):
    port = guard()
    hold_on(port, CUR)                                                # the test is running the household's own model
    r = ask(port, parking("Alex's agent", CUR)).getresponse()
    got = json.loads(r.read())
    assert r.status == 503 and got["error"]["code"] == model_guard.BUSY_CODE and got["error"]["reason"] == "testing"
    waiting = ask(port, named("Robin's agent", "are you there"))      # named, cannot park: waits, as before
    assert until(lambda: call(port)[1]["queue"]["waiting"] == 1)
    r = ask(port, {**SPOKEN, "model": CUR}).getresponse()
    assert "The model is being tested until 14:00." in r.read().decode()
    unnamed_spoken = {"model": CUR, "stream": True, "messages": [                # a speaker turn that names no agent
        {"role": "system", "content": f"Your answer is {model_guard.WARM_MARK}."}, {"role": "user", "content": "hi"}]}
    assert "The model is being tested" in ask(port, unnamed_spoken).getresponse().read().decode()
    sub = {**side(CUR, "a child's step"), "user": f"{model_guard.SUB_MARK}:Alex's agent"}     # a household sub-agent's
    child = ask(port, sub)
    assert until(lambda: call(port)[1]["queue"]["waiting"] == 2)
    assert Upstream.seen == []                                        # none of it reached the model
    assert b"three" in ask(port, named(BENCH, "a check")).getresponse().read()   # the test's named requests: as ever
    assert b"three" in ask(port, side(CUR, "its side call")).getresponse().read()
    assert [t for _, t in asked(port)] == ["a check", "its side call"]
    call(port, "DELETE", "/guard/hold")
    for c in (waiting, child):
        assert b"three" in c.getresponse().read()


def test_held_with_no_model_said_an_unnamed_request_waits_as_before(guard):
    port = guard()
    assert "model" not in hold_on(port)[1]["hold"]                    # a test from before this: it says no model
    waiting = ask(port, side(BIG))
    assert until(lambda: call(port)[1]["queue"]["waiting"] == 1)
    assert call(port)[1]["queue"]["line"][0]["who"] == "person" and Upstream.seen == []
    assert hold_on(port, BIG)[0] == 200                               # said now: those waiting are not looked at again
    assert b"three" in ask(port, side(BIG, "new")).getresponse().read()         # (their caller asks again), new ones pass
    assert hold_on(port, 7)[1]["hold"]["model"] == BIG                # not a model id: as it was
    call(port, "DELETE", "/guard/hold")
    assert b"three" in waiting.getresponse().read()


def test_the_tests_own_door_is_as_before_held_or_not(guard):
    port = guard()
    hold_on(port, BIG)
    r = ask(port, side(CUR, "direct"), path="/test/v1/chat/completions").getresponse()      # another model, no name
    assert r.status == 200 and b"three" in r.read()
    call(port, "DELETE", "/guard/hold")
    assert b"three" in ask(port, side(CUR, "direct 2"), path="/test/v1/chat/completions").getresponse().read()
    assert call(port, "POST", "/test/guard/test-model", {"model": BIG})[1] == {"ok": True, "model": BIG}
    rows = rows_after(port, 2)
    assert [r["who"] for r in rows] == ["test", "test"] and Upstream.seen[0][0] == "/v1/chat/completions"
    assert Upstream.seen[0][1] == side(CUR, "direct")                 # passed on unchanged


# ── a test that gives way (no hold) ──────────────────────────────────────────────────────────

def test_giving_way_an_unnamed_request_for_the_candidate_is_the_tests_and_stands_behind_the_household(guard):
    port = guard()
    assert b"three" in ask(port, side(BIG, "before")).getresponse().read()
    assert rows_after(port, 1)[-1]["who"] == "person"                 # nothing said: a person's, as ever
    assert call(port, "POST", "/guard/test-model", {"model": "lm-studio/" + BIG}) == (200, {"ok": True, "model": BIG})
    assert call(port)[1]["test_model"] == BIG and call(port)[1]["hold"] is None
    Upstream.hold = threading.Event()
    first = ask(port, named("Alex's agent", "a long reply"))          # the household has the model
    assert until(lambda: call(port)[1]["queue"]["running"] == 1)
    mine = ask(port, side(BIG, "side call"))                          # the bench agent's side call, then a message
    assert until(lambda: call(port)[1]["queue"]["test_waiting"] == 1)
    theirs = ask(port, named("Robin's agent", "a message"))
    own = ask(port, side(CUR, "logos's own"))                         # no name, the household's model: a person's
    assert until(lambda: call(port)[1]["queue"]["waiting"] == 3)
    line = call(port)[1]["queue"]
    assert [w["who"] for w in line["line"]] == ["person", "person", "test"] and line["test_waiting"] == 1
    Upstream.hold.set()
    for c in (first, theirs, own, mine):
        assert b"three" in c.getresponse().read()
    assert [t for _, t in asked(port)][1:] == ["a long reply", "a message", "logos's own", "side call"]
    rows = rows_after(port, 5)
    assert [(r["who"], r.get("agent")) for r in rows[1:]] == [("person", "Alex's agent"), ("person", "Robin's agent"),
                                                                ("person", None), ("test", None)]
    # the classifier (gateway/testing_ground.py Watch): the side call is the test's own, not "the household used the model"
    # (the side call's row alone: the household's, released with it, can end in the same millisecond)
    w = tg.Watch(BIG, {"candidate": True, "limit_s": 9000}, rows[-1]["ended"] - 0.001)
    w.rows(rows[-1:])
    assert w.events == []
    # the household's model again: nothing named, and the same request is a person's
    assert call(port, "POST", "/guard/test-model", {"model": ""}) == (200, {"ok": True, "model": None})
    assert b"three" in ask(port, side(BIG, "after")).getresponse().read()
    assert rows_after(port, 6)[-1]["who"] == "person" and call(port)[1]["test_model"] is None
    assert call(port, "POST", "/guard/test-model", {"model": 7})[0] == 400
    assert call(port, "POST", "/guard/test-model", {})[1]["model"] is None


def test_giving_way_what_the_test_said_ends_by_itself(guard):
    port = guard(test_model_keep=0.4)
    call(port, "POST", "/guard/test-model", {"model": BIG})
    assert b"three" in ask(port, side(BIG)).getresponse().read()
    assert rows_after(port, 1)[-1]["who"] == "test"
    time.sleep(0.6)                                                   # the test died without a word
    assert call(port)[1]["test_model"] is None
    assert b"three" in ask(port, side(BIG)).getresponse().read()
    assert rows_after(port, 2)[-1]["who"] == "person"


# ── scripts/logos-testing-ground ─────────────────────────────────────────────────────────────

class Http:
    def __init__(self):
        self.sent = []

    def __call__(self, url, *, data=None, headers=None, timeout=10, method=None):
        body = json.loads(data) if data is not None else None
        self.sent.append((url.rsplit("/", 1)[-1], body))
        return json.dumps({"ok": True, "hold": {"until": 1}, "released": True}).encode()


def test_the_holder_says_the_model_at_each_change_and_with_every_hold_after():
    script, http = _script(), Http()
    end = dt.datetime.now() + dt.timedelta(hours=2)
    h = script.Holder(http, "http://guard", end, say=lambda s: None, every=0.05)
    assert h.start() and "model" not in http.sent[0][1]               # before the first model: the hold alone
    h.running(CUR)
    assert http.sent[-1] == ("hold", {"until": end.timestamp(), "by": "test", "says": f"{end:%H:%M}", "model": CUR})
    h.running(BIG)
    assert http.sent[-1][1]["model"] == BIG                           # at once, not at the next minute
    n = len(http.sent)
    time.sleep(0.3)
    assert len(http.sent) > n and all(b["model"] == BIG for _, b in http.sent[n:])      # said again, with the model
    h.release()
    n = len(http.sent)
    h.running(CUR)                                                    # after the release nothing sets the hold again
    time.sleep(0.15)
    assert [u for u, b in http.sent[n:] if not (b or {}).get("release")] == []


def test_a_test_that_gives_way_names_a_candidate_only_and_takes_it_back():
    script, http = _script(), Http()
    n = script.Naming(http, "http://guard", CUR, every=0.05)
    n.running(CUR)
    assert http.sent == []                                            # the household's own model: nothing said
    n.running(BIG)
    assert http.sent == [("test-model", {"model": BIG})]
    time.sleep(0.3)
    assert len(http.sent) >= 3 and all(s == ("test-model", {"model": BIG}) for s in http.sent)       # said again
    n.running(CUR)
    assert http.sent[-1] == ("test-model", {"model": ""})             # the current model's run: taken back at once
    k = len(http.sent)
    time.sleep(0.15)
    assert len(http.sent) == k
    n.running(BIG)
    n.release()
    assert http.sent[-1] == ("test-model", {"model": ""})
    k = len(http.sent)
    time.sleep(0.15)
    assert len(http.sent) == k

    def down(*a, **kw):
        raise OSError("refused")
    quiet = script.Naming(down, "http://guard", CUR)
    quiet.running(BIG)                                                # a guard that does not answer: never the night's trouble
    quiet.release()


def _night(script, monkeypatch, sent):
    real = HoldRuntime.http

    def http(self, url, *, data=None, **kw):
        if data is not None and ("/guard/hold" in url or "/guard/test-model" in url):
            sent.append((url.rsplit("/", 1)[-1], json.loads(data)))
        return real(self, url, data=data, **kw)
    monkeypatch.setattr(HoldRuntime, "http", http)
    monkeypatch.setattr(script, "screen", lambda m, *a, **k: sent.append(("screen", m)) or {})
    monkeypatch.setattr(script, "run_eval", lambda m, *a, **k: sent.append(("run", m)) or {"path": None})

    def run_night(**kw):
        for m in (CUR, BIG):
            kw["screen"](m)
            kw["run_eval"](m, {})
        return {"id": "r1", "night": kw["night"], "started_at": time.time(), "outcome": "skipped", "reason": "made up",
                "notes": [], "results": {}, "builds": []}
    monkeypatch.setattr(tg, "run_night", run_night)


def test_the_night_tells_the_guard_before_each_screening_and_each_run(alone):
    script, monkeypatch = alone
    monkeypatch.setattr(script, "HOLD_EVERY_S", 60.0)
    sent = []
    _night(script, monkeypatch, sent)
    assert script.main() == 0                                         # on its own: with the hold, every model
    steps = [(k, v.get("model") if isinstance(v, dict) else v) for k, v in sent if not (isinstance(v, dict) and v.get("release"))]
    assert steps == [("hold", None), ("hold", CUR), ("screen", CUR), ("hold", CUR), ("run", CUR),
                     ("hold", BIG), ("screen", BIG), ("hold", BIG), ("run", BIG)]
    del sent[:]
    monkeypatch.setattr(sys, "argv", ["logos-testing-ground", "run", "--now", "--hours", "2"])
    assert script.main() == 0                                         # giving way: the candidate only, taken back at the end
    assert sent == [("screen", CUR), ("run", CUR), ("test-model", {"model": BIG}), ("screen", BIG),
                    ("test-model", {"model": BIG}), ("run", BIG), ("test-model", {"model": ""})]
