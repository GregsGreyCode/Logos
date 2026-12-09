"""The Models page's week (9 Dec, gateway/model_stats.py): what the model guard's log and the model PC's looks add up to."""
import json
import stat
import time

import pytest

from gateway import model_guard as g
from gateway import model_stats as ms

T0 = 1_800_000_000          # a fixed "now"


def line(at, **r):
    stamp = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(at))
    return f"{stamp}.000000001Z " + json.dumps({"event": "chat", "status": 200, **r})


@pytest.fixture
def stats(tmp_path):
    return ms.Stats(tmp_path / "model-stats.json", clock=lambda: T0)


def test_the_first_word_the_slow_replies_and_what_failed(stats):
    rows = [line(T0 - 3600 + i, who="person", agent="gary", waited_s=0, seconds=10 + i, first_s=1 + i, prompt_tokens=1000 * (i + 1),
                 completion_tokens=100) for i in range(9)]
    rows += [line(T0 - 600, who="person", agent="gary", waited_s=30, seconds=200, first_s=60, prompt_tokens=90000, completion_tokens=50),
             line(T0 - 500, who="scheduled", agent="bela", waited_s=5, seconds=40, first_s=3, prompt_tokens=2000, completion_tokens=10),
             line(T0 - 400, who="person", agent="gary", status="dropped", seconds=3),
             line(T0 - 300, who="person", agent="gary", status="loop_cut", seconds=3),
             line(T0 - 200, who="person", agent="gary", status=500, seconds=1),
             line(T0 - 150, who="person", agent="gary", seconds=5, first_s=1, cut=True),
             line(T0 - 120, who="person", agent="gary", status="stopped", seconds=0),
             time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(T0 - 100)) + ".000000001Z " + json.dumps({"event": "chat_off", "who": "speaker", "agent": "household"})]
    assert stats.feed(rows) == len(rows)
    assert stats.feed(rows) == 0                                   # each line once, whatever is read again
    s = stats.summary({"gary": 100000, "bela": 100000})
    assert s["first"]["n"] == 11 and s["first"]["median"] == 5.0 and s["first"]["p95"] == 60 and s["first"]["worst"] == 60
    assert s["first_with_wait"]["worst"] == 90                     # the wait in the queue counted with it
    assert s["reply"]["p95"] == 200 and s["reply"]["median"] == 14.0
    f = s["failures"]
    assert (f["dropped"], f["loop_cut"], f["error"], f["cut"], f["model_off"], f["stopped"]) == (1, 1, 1, 1, 1, 1)
    assert f["total"] == 5                                         # a reply someone stopped is not a failure
    assert s["requests"] == len(rows) and s["answered"] == 12
    # a scheduled job nobody waits for is not in the first-word figures
    assert [w["who"] for w in s["who"]] == ["person", "scheduled"] and s["who"][1]["requests"] == 1


def test_how_full_each_agents_window_got_and_only_for_the_agents_a_person_may_see(stats):
    stats.feed([line(T0 - 900, who="person", agent="gary", seconds=5, prompt_tokens=20000, completion_tokens=5),
                line(T0 - 800, who="person", agent="gary", seconds=5, prompt_tokens=90000, completion_tokens=5),
                line(T0 - 700, who="person", agent="gary", seconds=5, prompt_tokens=40000, completion_tokens=5),
                line(T0 - 650, who="sub", agent="gary", seconds=5, prompt_tokens=99000, completion_tokens=5),    # its sub-agent's own prompt
                line(T0 - 600, who="person", agent="bela", seconds=50, prompt_tokens=1000, completion_tokens=5)])
    s = stats.summary({"gary": 100000})
    gary = next(c for c in s["context"] if c["agent"] == "gary")
    assert gary == {"agent": "gary", "window": 100000, "last": 40000, "largest": 90000, "median": 40000, "near": 1, "requests": 3}
    assert next(c for c in s["context"] if c["agent"] == "bela")["window"] is None
    assert [a["agent"] for a in s["agents"]] == ["bela", "gary"]              # by how long each held the model
    mine = stats.summary({"gary": 100000}, only={"gary"})
    assert [a["agent"] for a in mine["agents"]] == ["gary"] and [c["agent"] for c in mine["context"]] == ["gary"]
    assert mine["answered"] == 5                                              # the totals count everyone


def test_tools_used_and_failed_steps_per_answer_and_busy_hours(stats):
    stats.feed([line(T0 - 900, who="person", agent="gary", seconds=5, waited_s=0, calls=True),
                line(T0 - 890, who="person", agent="gary", seconds=5, waited_s=12, calls=True, tools_back=["web_search"]),
                line(T0 - 880, who="person", agent="gary", seconds=5, waited_s=0, tools_back=["terminal", "web_search"], tools_failed=["terminal"]),
                line(T0 - 870, who="person", agent="gary", seconds=5, waited_s=0)])
    s = stats.summary()
    t = s["tools"]
    assert (t["steps"], t["answers"], t["per_answer"], t["used"], t["failed"], t["known"]) == (2, 2, 1.0, 3, 1, True)
    assert t["top"][0] == {"tool": "web_search", "used": 2, "failed": 0} and t["top"][1] == {"tool": "terminal", "used": 1, "failed": 1}
    assert s["failures"]["tools"] == 1
    hour = time.localtime(T0 - 890).tm_hour
    assert s["hours"][hour]["requests"] == 4 and s["hours"][hour]["wait"] == 3.0 and s["hours"][hour]["worst"] == 12
    assert s["daily"][-1]["requests"] == 4 and s["daily"][-1]["waited"] == 1


def test_time_the_model_was_not_there_loads_and_the_gpu(tmp_path):
    now = [T0]
    stats = ms.Stats(tmp_path / "model-stats.json", clock=lambda: now[0])
    up = lambda state="ready", used=14: {"up": True, "kind": "llama-swap", "models": [{"model": "model-a", "state": state}],
                                         "gpus": [{"memory_used_bytes": used * 2 ** 30, "memory_total_bytes": 16 * 2 ** 30,
                                                   "temperature_celsius": 60, "power_watts": 200, "util_percent": 50}]}
    down = {"up": False, "kind": "", "models": [], "gpus": []}
    def look(snap, off=None, game=False, step=15):
        now[0] += step
        stats.sample([snap], off, game, now[0])
    look(up()); look(up()); look(up())                      # 30 s watched, there
    look(down, True, True); look(down, True, True)          # the first look it is gone is not yet "lost"; 15 s in a game
    look(down, True, False)                                  # 15 s plainly off
    look(up("starting"), False); look(up("starting"), False); look(up("ready"), False)      # back: loading for 30 s
    look(up(), False, step=600)                              # a gap (the dashboard was down): not counted
    s = stats.summary(now=now[0])
    a = s["availability"]
    assert a["game_s"] == 15 and a["off_s"] == 15 and a["lost_s"] == 30 and a["watched_s"] == 120
    assert a["up"] == 75.0
    assert s["loads"]["n"] == 1 and s["loads"]["median_s"] == 30 and s["loads"]["last"][0]["m"] == "model-a"
    assert s["gpu"] and s["gpu"][0][1] == 14.0 and s["gpu"][0][2] == 16.0 and s["gpu"][0][3] == 60 and s["gpu"][0][4] == 200
    stats.save(force=True)
    assert stat.S_IMODE((tmp_path / "model-stats.json").stat().st_mode) == 0o600
    again = ms.Stats(tmp_path / "model-stats.json", clock=lambda: now[0])
    assert again.summary(now=now[0])["availability"] == a           # a restart of the dashboard keeps the week


def test_what_is_older_than_the_week_is_forgotten_and_nothing_kept_is_text(tmp_path):
    now = [T0]
    stats = ms.Stats(tmp_path / "model-stats.json", clock=lambda: now[0])
    stats.feed([line(T0 - 10, who="person", agent="gary", seconds=5, tools_back=["terminal"])])
    assert stats.summary()["requests"] == 1
    now[0] += 9 * 86400
    stats.save(force=True)
    assert stats.summary()["requests"] == 0 and json.loads((tmp_path / "model-stats.json").read_text())["rows"] == []
    assert set(json.loads(json.dumps({"t": 1, "w": "person", "a": "gary", "s": 5.0, "tb": ["terminal"]}))) <= {"t", "w", "a", "s", "q", "f", "p", "c", "st", "k", "x", "tb", "tf"}


def test_the_guard_names_the_tools_a_request_brings_back_and_which_failed_never_their_text():
    body = json.dumps({"messages": [
        {"role": "user", "content": "x"},
        {"role": "assistant", "tool_calls": [{"id": "a", "function": {"name": "mcp__logos_web__weather"}}, {"id": "b", "function": {"name": "terminal"}}]},
        {"role": "tool", "tool_call_id": "a", "content": "{\"temp\": 9, \"note\": \"no error here\"}"},
        {"role": "tool", "tool_call_id": "b", "content": "{\"error\": \"no such file: /secret/path\"}"}]}).encode()
    assert g.tools_back(body) == (["mcp__logos_web__weather", "terminal"], ["terminal"])
    assert g.tools_back(json.dumps({"messages": [{"role": "user", "content": "hi"}]}).encode()) == ([], [])
    assert g.tools_back(b"not json") == ([], [])
    for text, failed in (("Error: boom", True), ("{\"success\": false}", True), ("{\"ok\": true}", False), ("The error rate fell", False),
                         ("", False), ("Traceback (most recent call last):", True)):
        assert g.result_failed(text) is failed, text
