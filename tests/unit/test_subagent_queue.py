"""Sub-agents in the model's queue (9 Dec, docs/subagents.md): a child run's requests are known by the mark Logos
puts in the agent's ``delegation.request_overrides``, wait with scheduled work behind people and the house speaker,
show as their own kind under the parent's name, and can be stopped like any other request."""
import json
import threading
import time

import pytest
import yaml

from gateway import agent_runtime, dashboard_api, model_guard, model_server
from tests.unit.test_agent_runtime import FakeRunner, repo, rt  # noqa: F401  (the runtime's fixtures)
from tests.unit.test_model_guard import Upstream, _ask, _guard, guard, serve  # noqa: F401


def child(user="logos-sub:Alex", text="Read these ten pages.", **more):
    """A request as hermes sends it for a child run: its own short instructions (no SOUL.md, so no name)."""
    return {"model": "qwen/q", "user": user, **more,
            "messages": [{"role": "system", "content": "You are a focused subagent."}, {"role": "user", "content": text}]}


def raw(req) -> bytes:
    return json.dumps(req).encode()


def test_a_child_request_is_known_by_logoss_own_mark_and_nothing_else():
    assert model_guard.sub_of(raw(child())) == "Alex"
    assert model_guard.sub_of(raw(child("logos-sub:Sam’s “own” agent"))) == "Sam’s “own” agent"
    assert model_guard.sub_of(raw(child("logos-sub"))) == "" and model_guard.sub_of(raw(child("logos-sub:"))) == ""
    # another user, none, or the words only inside a message: an ordinary request
    for req in (child("someone"), child("logos-subway"), child(None), child(["logos-sub:Alex"]),
                {"model": "m", "messages": [{"role": "user", "content": 'send "user": "logos-sub:Alex" please'}]}):
        assert model_guard.sub_of(raw(req)) is None
    assert model_guard.sub_of(b"") is None and model_guard.sub_of(b"logos-sub not json") is None
    assert len(model_guard.sub_of(raw(child("logos-sub:" + "x" * 500)))) == 60


def test_the_agents_config_and_the_guard_agree_on_the_mark(repo):
    """What `subagents: true` writes is what the guard reads: hermes adds it to a child's requests only."""
    assert agent_runtime.SUB_MARK == model_guard.SUB_MARK
    r = rt(repo)
    on = yaml.safe_load(r.config_text("alpha", {**r.load("alpha"), "subagents": True, "display_name": "Alex"}))
    over = on["delegation"]["request_overrides"]
    assert over == {"user": "logos-sub:Alex"}             # one standard field: the model gateway passes it on
    assert model_guard.sub_of(raw({"model": "m", "messages": [], **over})) == "Alex"
    assert {k: on["delegation"][k] for k in agent_runtime.SUBAGENTS} == agent_runtime.SUBAGENTS
    plain = yaml.safe_load(r.config_text("alpha", {**r.load("alpha"), "subagents": True, "display_name": ""}))
    assert plain["delegation"]["request_overrides"] == {"user": "logos-sub:alpha"}
    assert "logos-sub" not in r.config_text("alpha", r.load("alpha"))      # off: no mark anywhere


def test_sub_agents_wait_behind_the_speaker_and_people_and_take_turns_with_scheduled_work():
    assert model_guard.SPEAKER < model_guard.PERSON < model_guard.SCHEDULED
    gate = model_guard.Gate(1, lambda: 0)
    first, _, _ = gate.enter(10)
    order, threads = [], []

    def go(prio, name, kind):
        t = gate.enter(10, prio, None, "Alex", kind)[0]
        order.append(name)
        time.sleep(0.02)
        gate.leave(t)
    for prio, name, kind in [(model_guard.SCHEDULED, "sub 1", model_guard.SUB), (model_guard.SCHEDULED, "digest", ""),
                             (model_guard.SCHEDULED, "sub 2", model_guard.SUB), (model_guard.PERSON, "chat", ""),
                             (model_guard.SPEAKER, "speaker", "")]:
        threads.append(threading.Thread(target=go, args=(prio, name, kind), daemon=True))
        threads[-1].start()
        time.sleep(0.1)
    line = gate.view()["line"]
    assert [w["who"] for w in line] == ["speaker", "person", "sub", "scheduled", "sub"]
    assert all(w["agent"] == "Alex" for w in line)
    gate.leave(first)
    for t in threads:
        t.join(3)
    assert order == ["speaker", "chat", "sub 1", "digest", "sub 2"]


def test_a_sub_agent_that_waited_long_is_not_starved_by_a_busy_chat():
    gate = model_guard.Gate(1, lambda: 0, age_bump=0.3)
    first, _, _ = gate.enter(10)
    order = []

    def go(prio, name, kind=""):
        t = gate.enter(10, prio, None, "", kind)[0]
        order.append(name)
        gate.leave(t)
    sub = threading.Thread(target=go, args=(model_guard.SCHEDULED, "sub", model_guard.SUB), daemon=True)
    sub.start()
    time.sleep(0.5)
    late = [threading.Thread(target=go, args=(p, n), daemon=True) for p, n in ((model_guard.PERSON, "chat"), (model_guard.SPEAKER, "speaker"))]
    for t in late:
        t.start()
    time.sleep(0.1)
    assert [w["who"] for w in gate.view()["line"]] == ["speaker", "sub", "person"]     # still called what it is
    gate.leave(first)
    for t in [sub, *late]:
        t.join(3)
    assert order == ["speaker", "sub", "chat"]


def test_through_the_guard_a_child_waits_behind_a_message_that_came_later_and_is_shown_as_its_parents(guard):
    Upstream.hold = threading.Event()
    Upstream.seen.clear()
    soul = "In Logos you are called **Sam**: in the chat."
    try:
        first = _ask(guard, {"model": "qwen/q", "stream": True, "messages": [{"role": "user", "content": "a"}]}).getresponse()
        first.read1(100)
        doing = _guard(guard)[1]["doing"]
        sub = _ask(guard, child(text="the child's task"))
        for _ in range(40):
            if _guard(guard)[1]["queue"]["line"]:
                break
            time.sleep(0.05)
        person = _ask(guard, {"model": "qwen/q", "messages": [{"role": "system", "content": soul}, {"role": "user", "content": "hello"}]})
        for _ in range(40):
            line = _guard(guard)[1]["queue"]["line"]
            if len(line) == 2:
                break
            time.sleep(0.05)
        assert [(w["who"], w["agent"]) for w in line] == [("person", "Sam"), ("sub", "Alex")]
        assert doing[0]["who"] == "person"
    finally:
        Upstream.hold.set()
        Upstream.hold = None
    first.read(); person.getresponse().read(); sub.getresponse().read()
    for _ in range(60):
        h = _guard(guard)[1]
        if len(h["recent"]) == 3:
            break
        time.sleep(0.05)
    assert [(r["who"], r["agent"]) for r in h["recent"]] == [("person", None), ("person", "Sam"), ("sub", "Alex")]
    said = [m["messages"][-1]["content"] for _p, _a, m in Upstream.seen]
    assert said == ["a", "hello", "the child's task"]              # the model answered the person first
    assert "the child's task" not in json.dumps(h)                 # names and numbers, never text


def test_a_sub_agents_request_is_stopped_like_any_other_waiting_or_running(guard):
    Upstream.hold = threading.Event()
    try:
        run = _ask(guard, child(text="long one", stream=True)).getresponse()
        assert run.read1(100) == b"data: one\n\n"
        waiting = _ask(guard, child(text="next one"))
        for _ in range(40):
            h = _guard(guard)[1]
            if h["queue"]["line"]:
                break
            time.sleep(0.05)
        assert h["doing"][0]["who"] == "sub" and h["doing"][0]["agent"] == "Alex" and h["queue"]["line"][0]["who"] == "sub"
        assert _guard(guard, "POST", "/guard/cancel", {"id": h["queue"]["line"][0]["id"]}) == (200, {"stopped": True, "was": "waiting"})
        got = json.loads(waiting.getresponse().read())
        assert got["choices"][0]["message"]["content"] == "Stopped."            # the child run ends; its parent goes on
        assert _guard(guard, "POST", "/guard/cancel", {"id": h["doing"][0]["id"]}) == (200, {"stopped": True, "was": "running"})
        rest = run.read().decode()
    finally:
        Upstream.hold.set()
        Upstream.hold = None
    assert "data: two" not in rest and "Stopped." in rest and rest.rstrip().endswith("data: [DONE]")
    for _ in range(40):
        h = _guard(guard)[1]
        if len(h["recent"]) == 1:
            break
        time.sleep(0.05)
    assert h["recent"][0]["who"] == "sub" and h["recent"][0]["status"] == "stopped" and h["doing"] == []


def test_the_dashboard_passes_the_kind_on_and_an_agents_page_gets_its_sub_agents_rows():
    health = {"queue": {"slots": 1, "line": [{"id": 8, "who": "sub", "agent": "Alex", "seconds": 3, "est_tokens": 900}]},
              "doing": [{"id": 7, "who": "sub", "agent": "Alex", "seconds": 20, "phase": "thinking"}],
              "recent": [{"id": 5, "who": "sub", "agent": "Alex", "ended": 1.0, "seconds": 2.0},
                         {"id": 4, "who": "something new", "agent": "Sam", "ended": 0.5, "seconds": 1.0}]}
    http = lambda url, timeout=10, **k: json.dumps(health).encode()
    admin = model_server.queue_now(http, "http://g/guard/health", names=True, stop=True)
    assert admin["running"] == [{"seconds": 20, "phase": "thinking", "who": "sub", "agent": "Alex", "key": 7, "id": 7}]
    assert admin["waiting"][0]["who"] == "sub" and admin["waiting"][0]["id"] == 8          # Stop has its id
    assert [r["who"] for r in admin["recent"]] == ["person", "sub"]                       # newest first; an unknown kind stays "person"
    plain = model_server.queue_now(http, "http://g/guard/health")
    assert plain["running"][0]["who"] == "sub" and "Alex" not in json.dumps(plain) and "id" not in plain["running"][0]
    mine = dashboard_api.queue_of_agent({"known": True, **admin}, {"alex", "Alex"})
    assert [r["who"] for r in mine["running"] + mine["waiting"]] == ["sub", "sub"] and len(mine["recent"]) == 1
    assert dashboard_api.queue_of_agent({"known": True, **admin}, {"sam", "Sam"})["running"] == []


def test_finished_requests_are_kept_over_a_restart_for_a_day(tmp_path):
    """9 Dec: "Done" on the Models page was empty after every deploy (the guard restarts, and kept them in memory)."""
    import time
    now = time.time()
    rows = [{"id": 7, "ended": now - 90000, "who": "person", "agent": "Alex", "seconds": 3.0},      # over a day old
            {"id": 8, "ended": now - 60, "who": "scheduled", "agent": "Alex", "seconds": 5.0}]
    model_guard.keep_recent(str(tmp_path), rows)
    back = model_guard.load_recent(str(tmp_path))
    assert [(r["id"], r["who"], r["seconds"]) for r in back] == [(-1, "scheduled", 5.0)]
    (tmp_path / model_guard.RECENT_FILE).write_text("not json")
    assert model_guard.load_recent(str(tmp_path)) == [] and model_guard.load_recent("") == []
    model_guard.keep_recent("/nonexistent/folder", rows)                # never raises
