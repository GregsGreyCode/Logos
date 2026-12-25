"""The Models page's week (9 Dec, gateway/model_stats.py): what the model guard's log and the model PC's looks add up to."""
import json
import stat
import time

import pytest

from gateway import model_fit as mf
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
    assert stats.summary()["requests"] == 0          # the week no longer shows it; the 31-day rows keep it, without its tools
    assert json.loads((tmp_path / "model-stats.json").read_text())["rows"] == [{"t": T0 - 10, "w": "person", "a": "gary", "s": 5.0}]
    now[0] += 23 * 86400
    stats.save(force=True)
    assert json.loads((tmp_path / "model-stats.json").read_text())["rows"] == []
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


# ── the fixed prompt (11 Dec) ───────────────────────────────────────────────

def shape(talk=100, pics=0, msgs=1, tools=4000, rules=2000, memory=800, skills=200, persona=100, other=50):
    return {"c": {"persona": persona, "rules": rules, "memory": memory, "skills": skills, "other": other, "tools": tools, "talk": talk},
            "pics": pics, "msgs": msgs, "tools_n": 3, "groups": {"built_in": tools - 1000, "mail": 1000},
            "big": [["terminal", 2500], ["mcp_mail_send", 1000]]}


def test_prompt_tokens_are_shared_out_by_size():
    s = shape(talk=550)
    a = ms.apportion(7000, s)                                # 7,700 characters, 7,000 tokens: 0.909 a character
    assert a["talk"] == 500 and a["fixed"] == 6500 and sum(a["parts"].values()) == a["fixed"]
    assert a["parts"]["tools"] in (3636, 3637) and a["groups"]["mail"] == 909 and a["big"][0] == ["terminal", 2273]
    assert a["clean"] is True and a["tools_n"] == 3
    pic = ms.apportion(5000 + 2 * g.IMAGE_TOKENS, shape(talk=1000, pics=2, msgs=3))       # a picture is counted, not shared out
    assert pic["talk"] - 2 * g.IMAGE_TOKENS < 700 and pic["fixed"] + pic["talk"] == 5000 + 2 * g.IMAGE_TOKENS
    assert ms.apportion(0, s) is None and ms.apportion(100, {"c": {}}) is None and ms.apportion(100, {}) is None
    assert ms.apportion(20000, shape(talk=8000, msgs=6))["clean"] is False


def test_the_fixed_prompt_is_the_newest_clean_request_and_carried_talk_is_apart(stats):
    stats.feed([line(T0 - 900, who="person", agent="gary", seconds=5, prompt_tokens=8000, shape=shape(talk=200)),
                line(T0 - 600, who="person", agent="gary", seconds=5, prompt_tokens=12000, shape=shape(talk=5000, msgs=8))])
    f = stats.floor_of("gary")
    assert f["clean"] is True and f["kind"] == "person" and f["t"] == T0 - 900 and f["estimated"] is False
    assert 7000 < f["fixed"] < 8000                                             # the first request's, not the second's
    p = stats.summary()["prompt"]["agents"][0]
    assert p["agent"] == "gary" and p["talk"]["largest"] > 4000 and p["talk"]["median"] > 0
    assert p["fixed"] == f["fixed"] and p["fixed_range"]["least"] < p["fixed_range"]["most"] and p["clean"] is True
    assert sum(p["parts"].values()) == p["fixed"] and p["tools"]["largest"][0]["tool"] == "terminal"
    # only a request carrying much conversation: shown, not clean
    stats.feed([line(T0 - 300, who="person", agent="bela", seconds=5, prompt_tokens=12000, shape=shape(talk=6000, msgs=9))])
    b = stats.floor_of("bela")
    assert b["clean"] is False and b["fixed"] < 12000


def test_short_speaker_prompts_and_sub_agents_do_not_set_the_need(stats):
    stats.feed([line(T0 - 900, who="person", agent="household", seconds=5, prompt_tokens=24000, shape=shape(rules=9000)),
                line(T0 - 800, who="speaker", agent="household", seconds=5, prompt_tokens=7000, short=True, shape=shape(tools=500, rules=100, memory=50)),
                line(T0 - 700, who="sub", agent="household", seconds=5, prompt_tokens=60000, shape=shape())])
    s = stats.summary({"household": 118784})["prompt"]
    a = s["agents"][0]
    assert a["short"] is not None and a["short"] < 7000 and a["fixed"] > 20000
    assert s["need"]["fixed"] == a["fixed"] and s["need"]["agent"] == "household"
    assert a["fixed_range"]["most"] == a["fixed"]                         # the short turn's and the sub-agent's are not in it
    assert a["room"] == 95027 - a["fixed"] and a["mark"] == "ok"


def test_the_model_tests_requests_are_left_out(stats):
    stats.feed([line(T0 - 10, who="test", agent="probe", seconds=5, prompt_tokens=9000, shape=shape())])
    assert stats.floor_of("probe") is None and stats.summary()["prompt"] == {"agents": [], "need": None}
    assert "fx" not in stats.data["rows"][0]


def test_with_no_requests_an_agent_is_estimated_from_its_files():
    e = ms.estimate(1200, 12000, ["mail", "calendar"], {})
    assert e["estimated"] is True and sum(e["parts"].values()) == e["fixed"]
    assert e["parts"]["memory"] == int((12000 + ms.USER_PROFILE_CHARS) / ms.CHARS_PER_TOKEN) and e["parts"]["skills"] == ms.SKILLS_TOKENS
    assert e["groups"] == {"built_in": ms.BUILT_IN_TOOLS_TOKENS, "mail": ms.SERVER_TOOLS_TOKENS, "calendar": ms.SERVER_TOOLS_TOKENS}
    m = ms.estimate(1200, 12000, ["mail", "calendar"], {"groups": {"mail": 6100}, "skills": 2600, "built_in": 9000, "cpt": 3.0})
    assert m["groups"] == {"built_in": 9000, "mail": 6100, "calendar": ms.SERVER_TOOLS_TOKENS} and m["parts"]["skills"] == 2600
    assert m["parts"]["rules"] == 4000


def test_a_measured_agent_teaches_the_estimate_and_an_unmeasured_one_is_shown_estimated(stats):
    stats.feed([line(T0 - 10, who="person", agent="gary", seconds=5, prompt_tokens=7000, shape=shape(talk=0, msgs=1))])
    learned = stats.learned()
    assert learned["groups"]["mail"] > 0 and learned["skills"] > 0 and learned["cpt"] > 0
    est = {"bela": ms.estimate(1000, 8000, ["mail"], learned)}
    s = stats.summary(estimates=est)["prompt"]
    bela = next(a for a in s["agents"] if a["agent"] == "bela")
    assert bela["estimated"] is True and bela["clean"] is False and bela["talk"] is None and bela["fixed"] > 0
    assert next(a for a in s["agents"] if a["agent"] == "gary")["estimated"] is False
    assert stats.floor_of("bela") is None and stats.floor_of("bela", est)["estimated"] is True


def test_floors_older_than_the_week_are_forgotten_and_hold_no_text(tmp_path):
    now = [T0]
    stats = ms.Stats(tmp_path / "model-stats.json", clock=lambda: now[0])
    stats.feed([line(T0 - 10, who="person", agent="gary", seconds=5, prompt_tokens=7000, shape=shape())])
    assert stats.floor_of("gary") is not None
    now[0] += 9 * 86400
    stats.save(force=True)
    assert json.loads((tmp_path / "model-stats.json").read_text())["floors"] == {}
    stats.feed([line(now[0] - 10, who="person", agent="gary", seconds=5, prompt_tokens=7000, shape=shape())])
    stats.save(force=True)
    kept = json.loads((tmp_path / "model-stats.json").read_text())["floors"]["gary"]["person"]["clean"]
    assert set(kept) == {"t", "fixed", "talk", "parts", "groups", "big", "tools_n", "m", "cpt"}
    assert all(isinstance(v, (int, float)) for v in kept["parts"].values())
    assert all(isinstance(n, str) and isinstance(v, int) for n, v in kept["big"])


def test_the_need_uses_the_largest_floor_and_names_only_visible_agents(stats):
    stats.feed([line(T0 - 900, who="person", agent="gary", seconds=5, prompt_tokens=50000, shape=shape()),
                line(T0 - 800, who="person", agent="bela", seconds=5, prompt_tokens=54000, shape=shape()),
                line(T0 - 700, who="speaker", agent="household", seconds=5, prompt_tokens=25000, shape=shape())])
    n = stats.need()
    assert 53000 < n["fixed"] < 54000                                      # 54,000 less its share that is conversation
    assert n["agent"] == "bela" and n["window_min"] == mf.window_need(n["fixed"])["window_min"] and n["rules"]["compress_at"] == 0.8
    assert stats.need(agents={"gary", "household"})["agent"] == "gary"
    s = stats.summary({"gary": 118784, "bela": 118784}, only={"gary"})["prompt"]
    assert [a["agent"] for a in s["agents"]] == ["gary"] and "agent" not in s["need"] and s["need"]["fixed"] == n["fixed"]
    # Gary's own mark is judged on the largest prompt any kind of his runs with
    assert s["agents"][0]["mark"] == "ok" and s["agents"][0]["room"] == 95027 - s["agents"][0]["fixed"]


# ── retention for the dashboard (13 Dec) ──

def _up(state="ready", used=14, temp=60, watts=200, util=50):
    return {"up": True, "kind": "llama-swap", "models": [{"model": "model-a", "state": state}],
            "gpus": [{"memory_used_bytes": used * 2 ** 30, "memory_total_bytes": 16 * 2 ** 30,
                      "temperature_celsius": temp, "power_watts": watts, "util_percent": util}]}


_DOWN = {"up": False, "kind": "", "models": [], "gpus": []}


def test_rows_are_kept_31_days_and_the_old_ones_lose_their_prompt_fields(tmp_path):
    now = [T0]
    stats = ms.Stats(tmp_path / "s.json", clock=lambda: now[0])
    stats.feed([line(T0 - 20 * 86400, who="person", agent="gary", seconds=5, tools_back=["terminal"], prompt_tokens=100)])
    stats.feed([line(T0 - 40 * 86400 + 1, who="person", agent="gary", seconds=5)])
    stats.data["rows"][0].update({"fx": 5, "tk": 6, "tf": ["x"]})
    stats.data["rows"].append({"t": T0 - 2 * 86400, "w": "person", "s": 1.0, "tb": ["t"], "fx": 1, "tk": 2})
    now[0] += 86400
    stats.save(force=True)
    rows = json.loads((tmp_path / "s.json").read_text())["rows"]
    assert len(rows) == 2                                    # the 41-day-old one went
    old, new = rows
    assert old["s"] == 5.0 and old["p"] == 100 and not {"tb", "tf", "fx", "tk"} & set(old)
    assert new["tb"] == ["t"] and new["fx"] == 1


def test_spans_open_close_and_merge(tmp_path):
    now = [T0]
    stats = ms.Stats(tmp_path / "s.json", clock=lambda: now[0])
    def look(snap, off=None, game=False, step=15):
        now[0] += step
        stats.sample([snap], off, game, now[0])
    look(_up()); look(_up()); look(_up("starting"), False); look(_up(), False)
    look(_DOWN, True, True); look(_DOWN, True, True); look(_DOWN, True, False)
    spans = stats.data["spans"]
    assert [s[2] for s in spans] == ["ready", "loading", "ready", "game", "off"]
    assert spans[0][1] == spans[1][0] and spans[3][0] < spans[3][1] == spans[4][0]       # closed at the change
    look(_up(), False, step=30)                              # ready again after the off span
    look(_up("starting"), False); look(_up(), False)
    n = len(stats.data["spans"])
    look(_up("starting"), False, step=60); look(_up(), False)    # loading, then ready again: new spans
    assert len(stats.data["spans"]) == n + 2
    gap = len(stats.data["spans"])
    look(_up(), False, step=600)                             # a long gap: a new span, not an extension
    assert len(stats.data["spans"]) == gap + 1
    one = ms.Stats(tmp_path / "t.json", clock=lambda: now[0])
    one.sample([_up()], None, False, T0); one.sample([_up()], None, False, T0 + 80); one.sample([_up()], None, False, T0 + 160)
    assert len(one.data["spans"]) == 1 and one.data["spans"][0][1] - one.data["spans"][0][0] == 160


def test_gpu_five_minute_points_fold_into_hours_after_eight_days(tmp_path):
    now = [T0]
    stats = ms.Stats(tmp_path / "s.json", clock=lambda: now[0])
    base = (T0 // 3600) * 3600
    for i, (used, temp, w, ut) in enumerate([(10, 50, 100, 20), (14, 70, 300, 60)]):
        now[0] = base + i * 300 + 5
        stats.sample([_up(used=used, temp=temp, watts=w, util=ut)], None, False, now[0])
    assert len(stats.data["gpu"]) == 2 and stats.data["gpu_h"] == []
    now[0] = base + 8 * 86400 + 3 * 3600
    stats.save(force=True)
    d = json.loads((tmp_path / "s.json").read_text())
    assert d["gpu"] == [] and d["gpu_m"] == []
    assert d["gpu_h"] == [[base, 12.0, 14.0, 70.0, 200.0, 40.0, 2]]
    now[0] = base + 32 * 86400
    stats.save(force=True)
    assert json.loads((tmp_path / "s.json").read_text())["gpu_h"] == []


def test_one_minute_gpu_points_for_three_hours(tmp_path):
    now = [T0]
    stats = ms.Stats(tmp_path / "s.json", clock=lambda: now[0])
    for i in range(8):
        now[0] = T0 + i * 15
        stats.sample([_up(used=10 + i)], None, False, now[0])
    assert 2 <= len(stats.data["gpu_m"]) <= 3
    now[0] = T0 + 4 * 3600
    stats.save(force=True)
    assert stats.data["gpu_m"] == []


def test_token_counters_per_slot_restarts_and_folding(tmp_path):
    now = [T0]
    stats = ms.Stats(tmp_path / "s.json", clock=lambda: now[0])
    c = lambda r, ca, g: {"prompt_tokens_total": r, "prompt_tokens_cached_total": ca, "tokens_predicted_total": g}
    assert ms.counter_delta(c(100, 40, 10), c(150, 60, 30)) == c(50, 20, 20)
    assert ms.counter_delta(c(100, 40, 10), c(20, 5, 3)) == c(20, 5, 3)         # restarted: from 0 again
    slot = (T0 // 300) * 300
    stats.add_tokens(c(50, 20, 20), slot + 1)
    stats.add_tokens(c(10, 0, 5), slot + 100)
    stats.add_tokens(c(0, 0, 0), slot + 200)
    stats.add_tokens(c(1, 1, 1), slot + 301)
    assert stats.data["tok"] == [[slot, 60, 20, 25], [slot + 300, 1, 1, 1]]
    now[0] = slot + 8 * 86400 + 600
    stats.save(force=True)
    d = json.loads((tmp_path / "s.json").read_text())
    assert d["tok"] == [] and d["tok_h"] == [[(slot // 3600) * 3600, 61, 21, 26]]


def test_a_file_from_before_these_keys_still_loads(tmp_path):
    f = tmp_path / "s.json"
    f.write_text(json.dumps({"since": T0, "last": [0, 0], "rows": [{"t": T0, "w": "person", "s": 2.0}], "off": {}, "seen": {},
                             "loads": [], "gpu": [[T0, 1, 16, 50, 100, 10, 1]], "floors": {}}))
    stats = ms.Stats(f, clock=lambda: T0)
    for k in ("gpu_h", "gpu_m", "spans", "tok", "tok_h"):
        assert stats.data[k] == []
    assert stats.summary()["requests"] == 1
    stats.save(force=True)


def test_40k_rows_save_quickly_and_under_the_size_guard(tmp_path, caplog):
    stats = ms.Stats(tmp_path / "s.json", clock=lambda: T0)
    stats.data["rows"] = [{"t": T0 - i * 60, "w": "person", "a": "gary", "q": 0.5, "s": 12.3, "f": 1.2, "p": 5000, "c": 200}
                          for i in range(ms.ROWS_MAX)]
    t = time.time()
    stats.save(force=True)
    assert time.time() - t < 5
    size = (tmp_path / "s.json").stat().st_size
    assert size < ms.MAX_BYTES


def test_a_file_over_4_mb_keeps_15_days_of_rows(tmp_path, caplog, monkeypatch):
    monkeypatch.setattr(ms, "MAX_BYTES", 20_000)
    stats = ms.Stats(tmp_path / "s.json", clock=lambda: T0)
    stats.data["rows"] = [{"t": T0 - i * 3600, "w": "person", "a": "gary", "s": 12.3, "p": 5000} for i in range(700)]
    with caplog.at_level("WARNING"):
        stats.save(force=True)
    assert "keeping 15 days" in caplog.text
    rows = json.loads((tmp_path / "s.json").read_text())["rows"]
    assert 0 < len(rows) <= 15 * 24 + 1 and min(r["t"] for r in rows) >= T0 - 15 * 86400


def test_a_test_request_is_kept_as_a_test_not_a_person(stats):
    # The guard logs the model test's and the test agents' requests as who "test"; they were stored as "person"
    # before 13 Dec, so a benchmark ran the household's figures.
    stats.feed([line(T0 - 60, who="test", agent="Benchmark agent", seconds=4),
                line(T0 - 50, who="test", seconds=2),
                line(T0 - 40, who="person", agent="gary", seconds=3)])
    assert [r["w"] for r in stats.data["rows"]] == ["test", "test", "person"]


def test_a_file_from_before_the_split_marks_when_tests_began_to_be_kept_apart(tmp_path):
    p = tmp_path / "model-stats.json"
    p.write_text(json.dumps({"rows": [], "since": T0 - 86400}))
    assert ms.Stats(p, clock=lambda: T0).data["split"] == {"tests": T0}
    assert ms.Stats(tmp_path / "new.json", clock=lambda: T0).data["split"] == {"tests": 0}
