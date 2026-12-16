"""The model test's with-and-without proof of one fix (15 Dec, docs/model-improvement.md): the test tells the guard which
version of a fix its own requests get (``POST /guard/test-fixes``); the household's requests, even for the same model,
never see it. Made-up servers only."""
import time

import pytest

from gateway import model_guard
from tests.unit.test_model_guard_test_kind import BENCH, Upstream, ask, call, named, until
from tests.unit.test_model_hold import CUR, Clocks, guard    # noqa: F401

PROFILES = {"order": [["*", "default"]], "profiles": {"default": {
    "sampling": {"thinking": {"temperature": 0.6}, "no_thinking": {}}, "thinking_levels": [], "fixes": [
        {"id": "guard-presence-penalty", "does": "presence_penalty", "on": True, "settings": {"presence_penalty": 1.5}, "models": []},
        {"id": "guard-sampling", "does": "sampling", "on": False, "settings": {}, "models": []}]}}}


@pytest.fixture(autouse=True)
def profiles():
    was = model_guard.PROFILES
    model_guard.use_profiles(PROFILES)
    yield
    model_guard.PROFILES = was


def sent(text):
    """What the model server was sent for the request whose last message is ``text``."""
    return next(s for path, s in Upstream.seen if path != "closed" and s["messages"][-1]["content"] == text)


def test_only_the_tests_requests_get_its_version_of_a_fix(guard):
    port = guard()
    off = [{"id": "guard-presence-penalty", "does": "presence_penalty", "on": False}]
    st, got = call(port, "POST", "/guard/test-fixes", {"model": "lm-studio/" + CUR, "fixes": off})
    assert st == 200 and got["model"] == CUR and got["fixes"] == ["guard-presence-penalty:off"] and got["applied"] == 0
    assert call(port)[1]["test_fixes"] == {"model": CUR, "fixes": ["guard-presence-penalty:off"], "applied": 0}
    assert b"three" in ask(port, named(BENCH, "bench without")).getresponse().read()
    assert b"three" in ask(port, named("Finch", "household")).getresponse().read()          # a person's agent, same model
    assert b"three" in ask(port, named(BENCH, "other model", model="example/model-b")).getresponse().read()
    assert "presence_penalty" not in sent("bench without")
    assert sent("household")["presence_penalty"] == 1.5                # the household never sees the test's version
    assert sent("other model")["presence_penalty"] == 1.5              # only for the model the test named
    assert call(port)[1]["test_fixes"]["applied"] == 1                 # the bench's one request had it
    assert call(port, "POST", "/guard/test-fixes", {"model": CUR, "fixes": off})[1]["applied"] == 1    # said again: kept
    # "with": a fix switched on for the test only, with its own sampling figures
    on = [{"id": "guard-sampling", "does": "sampling", "on": True, "settings": {"thinking": {"temperature": 0.9, "top_k": 20}}}]
    call(port, "POST", "/guard/test-fixes", {"model": CUR, "fixes": on})
    assert b"three" in ask(port, named(BENCH, "bench with")).getresponse().read()
    assert b"three" in ask(port, named("Finch", "household again")).getresponse().read()
    assert sent("bench with")["temperature"] == 0.9 and sent("bench with")["top_k"] == 20
    assert "temperature" not in sent("household again") and "top_k" not in sent("household again")
    rows = until(lambda: len(call(port)[1]["recent"]) >= 5 and call(port)[1]["recent"]) or []
    assert len(rows) >= 5
    # cleared: the profiles as they are, for everyone
    assert call(port, "POST", "/guard/test-fixes", {"model": "", "fixes": []})[1] == {"ok": True}
    assert call(port)[1]["test_fixes"] is None
    assert b"three" in ask(port, named(BENCH, "bench after")).getresponse().read()
    assert sent("bench after")["presence_penalty"] == 1.5


def test_a_bad_version_is_refused(guard):
    port = guard()
    for bad in ([{"id": "x", "does": "answer_the_test", "on": True}], [{"id": "", "does": "sampling", "on": True}],
                [{"id": "x", "does": "sampling", "on": "yes"}], "x", [{}] * 9):
        assert call(port, "POST", "/guard/test-fixes", {"model": CUR, "fixes": bad})[0] == 400
    assert call(port)[1]["test_fixes"] is None


def test_what_the_test_said_is_forgotten_after_two_minutes():
    c = Clocks()
    t = model_guard.TestFixes(clock=c.clock)
    t.set(CUR, [{"id": "a", "does": "loop_watch", "on": False}])
    assert t.get("lm-studio/" + CUR) and t.get("example/model-b") is None
    c.at += 121
    assert t.get(CUR) is None and t.view() == {}


def test_the_override_is_for_one_request_in_one_thread():
    p = model_guard.PROFILES
    p.over([{"id": "guard-presence-penalty", "does": "presence_penalty", "on": False}])
    assert p.fix(CUR, "presence_penalty") is None
    import threading
    seen = []
    th = threading.Thread(target=lambda: seen.append(p.fix(CUR, "presence_penalty")))
    th.start(); th.join()
    assert seen[0] and seen[0]["id"] == "guard-presence-penalty"      # another thread (another request): as it is
    p.over(None)
    assert p.fix(CUR, "presence_penalty")["on"] is True
    time.sleep(0)


def test_unnamed_requests_never_get_the_tests_version_even_during_a_hold(guard):
    """During a hold the household's own unnamed small calls for the held model pass as the test's: they must not get
    a with-and-without version of a fix. Only the bench agent's named requests do."""
    port = guard()
    assert call(port, "POST", "/guard/hold", {"until": time.time() + 600, "by": "test", "says": "14:00", "model": CUR})[0] == 200
    off = [{"id": "guard-presence-penalty", "does": "presence_penalty", "on": False}]
    call(port, "POST", "/guard/test-fixes", {"model": CUR, "fixes": off})
    unnamed = {"model": CUR, "stream": True, "messages": [{"role": "user", "content": "a small call that names no agent"}]}
    assert b"three" in ask(port, unnamed).getresponse().read()
    assert b"three" in ask(port, named(BENCH, "bench in the hold", model=CUR)).getresponse().read()
    assert sent("a small call that names no agent")["presence_penalty"] == 1.5     # the profile as it is
    assert "presence_penalty" not in sent("bench in the hold")
    assert call(port)[1]["test_fixes"]["applied"] == 1
    call(port, "DELETE", "/guard/hold")


def test_the_tests_agent_door_gets_the_tests_version_of_a_fix_and_the_profile(guard):
    """The test's door with the profile's fixes (/test/agent/v1, 16 Dec): its requests name no agent, but by their path
    they can only be the test's, so a with-and-without proof reaches them too (group chat, mail)."""
    port = guard()
    plain = lambda text: {"model": CUR, "stream": True, "messages": [{"role": "user", "content": text}]}
    assert b"three" in ask(port, plain("agent door, as it is"), "/test/agent/v1/chat/completions").getresponse().read()
    assert sent("agent door, as it is")["presence_penalty"] == 1.5            # the profile, as an agent's request
    off = [{"id": "guard-presence-penalty", "does": "presence_penalty", "on": False}]
    call(port, "POST", "/guard/test-fixes", {"model": CUR, "fixes": off})
    assert b"three" in ask(port, plain("agent door, without"), "/test/agent/v1/chat/completions").getresponse().read()
    assert b"three" in ask(port, plain("plain door"), "/test/v1/chat/completions").getresponse().read()
    assert b"three" in ask(port, plain("no door, no name")).getresponse().read()
    assert "presence_penalty" not in sent("agent door, without")             # the test's version
    assert "presence_penalty" not in sent("plain door")                      # as sent, as before
    assert sent("no door, no name")["presence_penalty"] == 1.5               # not the test's: the profile as it is
    assert call(port)[1]["test_fixes"]["applied"] == 1
    rows = until(lambda: len(call(port)[1]["recent"]) >= 4 and call(port)[1]["recent"]) or []
    assert [r["who"] for r in rows[-4:]] == ["test", "test", "test", "person"]
