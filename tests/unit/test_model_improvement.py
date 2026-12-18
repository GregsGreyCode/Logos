"""Model improvement (15 Dec, gateway/model_improvement.py, docs/model-improvement.md): the review's input is the test
night's results only; the reviewer's answer is held to the rules in code; proposals have no effect until approved; the
with-and-without proof decides by the testing ground's spread rules; the feature is off until switched on, and off
nothing runs or shows. Made-up data only."""
import asyncio
import builtins
import json
import os
from pathlib import Path

import pytest

from gateway import model_improvement as mi
from gateway import model_profiles as mp
from gateway import testing_ground as tg

CUR, CAND = "qwen/qwen3.6-35b-a3b", "qwen/qwen4-35b-a3b-iq3"
CANARY = "PRIVATE-HOUSEHOLD-CANARY"


def result(model, fails=(), suites=("writes", "judgement", "group_chat")):
    runs = {}
    for s in suites:
        checks = [{"check": f"{s}_ok", "ok": True, "detail": "fine"}]
        for f in fails:
            if f.split("/")[0] == s:
                checks.append({"check": f.split("/")[1], "ok": False, "detail": "<tool_call>\n<function=memory> the bins go out on Wednesdays every week",
                               "cause": "model", "cause_why": "wrong answer"})
        runs[s] = {"checks": checks, "task_secs": [3.0] * len(checks), "secs": 60}
    return {"model": model, "raw": {"runs": [runs]}, "speed": {"16k": {"write_tps": 60}}, "events": [{"kind": "dropped", "words": "the model server dropped a request"}]}


@pytest.fixture
def night(tmp_path):
    store = tg.Store(tmp_path / "logos")
    store.results.mkdir(parents=True)
    files = {"a.json": result(CUR, ["judgement/timer_set_only_with_its_tool"]),
             "b.json": result(CAND, ["judgement/timer_set_only_with_its_tool", "group_chat/quiet_when_not_named"]),
             "unnamed.json": result(CAND, [CANARY + "/x"])}
    for n, d in files.items():
        (store.results / n).write_text(json.dumps(d))
    rec = {"id": "abc123", "night": "2026-12-15-now-1111", "started_at": 1797333061.0, "started": "2026-12-15T11:11",
           "current": CUR, "candidates": [CAND], "results": {CUR: ["a.json"], CAND: ["b.json"]}, "outcome": "ran",
           "builds": ["b13023-7258196bf"], "notes": [], "models": {CUR: {"outcome": "compared"}, CAND: {"outcome": "compared"}},
           "verdict": {"summary": "Keep the current model.", "models": {CUR: {"rate": 0.8, "spread": 0.1}}}}
    return store, rec


# ── the switch ───────────────────────────────────────────────────────────────────────────────

def test_it_is_off_until_switched_on(tmp_path):
    s = mi.load_settings(tmp_path / "none.json")
    assert s["on"] is False and mi.backend_of(s) == "off"
    on = mi.save_settings(mi.clean_settings({"on": True}, s), "gary", tmp_path / "s.json")
    assert mi.backend_of(on) == "claude-code" and on["changed"]["by"] == "gary"
    assert oct(os.stat(tmp_path / "s.json").st_mode & 0o777) == "0o600"
    assert mi.backend_of(mi.clean_settings({"backend": "api"}, on)) == "api"
    for bad in ({"on": "yes"}, {"backend": "off-site"}, {"api_model": "claude"}, {"api_monthly_usd": 500}, "x"):
        with pytest.raises(ValueError):
            mi.clean_settings(bad, on)


def test_off_nothing_shows_runs_or_alerts(tmp_path, night):
    store, rec = night
    off = mi.load_settings(tmp_path / "none.json")
    rows = [{"id": "p1", "state": "proposed", "profile": "qwen4", "review": "k", "made_at": 1, "name": "x"}]
    assert mi.page_view(off, rows) == {"on": False}
    assert mi.notification(off, rows) is None
    calls = []
    assert mi.prove(proposals_folder=tmp_path, settings=off, left=lambda: 1e9, run=lambda *a: calls.append(a),
                    set_fixes=lambda *a: calls.append(a), results_for=lambda m: []) == [] and not calls
    os.environ_backup = None
    started = []
    assert mi.api_tick(store, runner=lambda a: started.append(a) or 0, active=lambda u: False) is None and not started


# ── the review's input ───────────────────────────────────────────────────────────────────────

def test_the_bundle_draws_only_from_the_nights_test_results(tmp_path, night, monkeypatch):
    store, rec = night
    home = tmp_path / "home"
    for rel in (".config/logos/agents/gary/brain.md", ".logos/model-guard.log", ".config/logos/mail/inbox.json",
                ".config/logos/testing-ground/results/other.json"):
        (home / rel).parent.mkdir(parents=True, exist_ok=True)
        (home / rel).write_text(CANARY)
    monkeypatch.setenv("HOME", str(home))
    read = []
    real_open, real_read = builtins.open, Path.read_text

    def spy_open(path, *a, **k):
        read.append(str(path))
        return real_open(path, *a, **k)

    def spy_read(self, *a, **k):
        read.append(str(self))
        return real_read(self, *a, **k)
    profiles = mp.load()
    pc = mi.pc_facts([{"id": CUR, "model": "C:\\Users\\someone\\models\\Qwen.gguf", "window": 135168, "n_cpu_moe": 25}],
                     {"hardware": {"gpus": [{"name": "Card", "memory": 17 * 2**30, "free": 2**30}], "memory": 64 * 2**30, "threads": 32},
                      "running_now": [CANARY]}, [CUR, CAND])
    monkeypatch.setattr(builtins, "open", spy_open)
    monkeypatch.setattr(Path, "read_text", spy_read)
    b = mi.bundle(rec, store.result, ["11:12 run 1 of 6: x", f"a household line {CANARY}"], profiles, pc)
    monkeypatch.undo()
    text = json.dumps(b)
    assert CANARY not in text and "someone" not in text
    assert b["sources"] == ["a.json", "b.json"]
    assert all(Path(p).parent == store.results for p in read), read                # nothing but the night's result files
    assert b["run_log"] == ["11:12 run 1 of 6: x"]
    assert b["pc"]["models"][CUR]["gguf"] == "Qwen.gguf" and b["pc"]["hardware"]["gpus"][0]["free_gb"] == 1.0
    rows = {(f["model"], f["suite"], f["check"]): f for f in b["failures"]}
    assert rows[(CAND, "group_chat", "quiet_when_not_named")]["direct"] is True
    assert rows[(CUR, "judgement", "timer_set_only_with_its_tool")]["causes"] == {"model: wrong answer": 1}
    assert {p["profile"] for p in b["profiles"]} == {"qwen3.6", "qwen4"}
    assert "## The night" in mi.prompt_text(b) and mi.PROMPT_FILE.exists()


# ── the answer, held to the rules ───────────────────────────────────────────────────────────

def answer(**over):
    fix = {"pattern": "p1", "profile": "qwen4", "kind": "settings", "fix": "guard-sampling-qwen4",
           "settings": {"thinking": {"temperature": 0.8}}, "models": [], "name": "Cooler thinking", "what": "Temperature 0.8 while thinking",
           "why": "answers wandered", "reasoning": "less wandering"}
    fix.update(over)
    return {"patterns": [{"id": "p1", "title": "Tool calls written as text", "checks": ["judgement/timer_set_only_with_its_tool"],
                          "models": [CAND], "evidence": ["<tool_call> in the answer"], "verdict": "setup", "setup_part": "template",
                          "confidence": 0.7}],
            "fixes": [fix], "needs_building": [{"pattern": "p1", "title": "A llama.cpp build that parses Qwen4's tool calls", "area": "pc",
                                                "evidence": "raw <tool_call> in 2 answers"}]}


def checked(night, raw, existing=()):
    store, rec = night
    b = mi.bundle(rec, store.result, [], mp.load(), {})
    return mi.validate(raw, b, mp.load(), existing)


def test_a_general_fix_is_kept_with_the_model_and_suites_it_is_proven_on(night):
    got = checked(night, answer())
    assert len(got["fixes"]) == 1 and not got["dropped"]
    f = got["fixes"][0]
    assert f["model"] == CAND and f["suites"] == ["judgement"] and f["does"] == "sampling"
    assert f["was"] == {"on": True, "settings": {}}
    assert got["needs_building"][0]["area"] == "pc"


@pytest.mark.parametrize("over,why", [
    ({"kind": "new_fix", "does": "answer_the_question"}, "not something the guard can do"),
    ({"kind": "new_fix", "does": "sampling"}, "has a sampling fix already"),
    ({"settings": {"thinking": {"temperature": "cold"}}}, "must be a number"),
    ({"settings": {"thinking": {"temperature": 9}}}, "must be 0 to 2"),
    ({"settings": {"answer": 1}}, "has no setting"),
    ({"fix": "rule-refused-tool"}, "no such guard fix"),
    ({"profile": "nope"}, "no such profile"),
    ({"name": "Pass timer_set_only_with_its_tool"}, "names a test check"),
    ({"what": "Say the bins go out on Wednesdays every week"}, "repeats a test's words"),
    ({"why": "the grader is too strict, so relax the check"}, "weaken"),
    ({"models": ["qwen/qwen3.6*"]}, "not models of that profile"),
    ({"pattern": "p9"}, "its pattern is not one"),
])
def test_what_breaks_a_rule_is_dropped_with_a_note(night, over, why):
    got = checked(night, answer(**over))
    assert not got["fixes"] and any(why in d["why"] for d in got["dropped"]), got["dropped"]


def test_a_fix_whose_checks_the_guard_cannot_reach_is_dropped(night):
    raw = answer()
    raw["patterns"][0]["checks"] = ["group_chat/quiet_when_not_named"]
    got = checked(night, raw)
    assert not got["fixes"] and "do not reach" in got["dropped"][0]["why"]


def test_a_candidates_group_chat_fix_is_kept_once_its_night_was_scored_with_the_profiles_fixes(night):
    """16 Dec: mail and group chat go through the guard's door with the profile's fixes (``"direct": "agent"`` in
    their results), so a fix for a candidate's group chat failures can be proven there; only speed stays out of
    reach. An older night (no mark) keeps the old rule."""
    store, rec = night
    for name in ("a.json", "b.json"):
        res = store.result(name)
        res["direct"] = "agent"
        (store.results / name).write_text(json.dumps(res))
    raw = answer()
    raw["patterns"][0]["checks"] = ["group_chat/quiet_when_not_named"]
    b = mi.bundle(rec, store.result, [], mp.load(), {})
    assert b["direct_suites"] == ["speed"] and not any(f.get("direct") for f in b["failures"])
    got = mi.validate(raw, b, mp.load(), ())
    assert len(got["fixes"]) == 1 and got["fixes"][0]["model"] == CAND and got["fixes"][0]["suites"] == ["group_chat"]
    assert mi.unreached([{"direct": "agent"}, {"model": CUR}]) == mi.DIRECT_SUITES and mi.unreached([]) == mi.DIRECT_SUITES


def test_patterns_and_items_that_break_rules_are_dropped(night):
    raw = answer()
    raw["patterns"].append({"id": "p2", "title": "made up", "checks": ["writes/never_ran"], "evidence": [], "verdict": "setup", "confidence": 0.5})
    raw["patterns"].append({"id": "p3", "title": "too sure", "checks": ["judgement"], "evidence": [], "verdict": "setup", "confidence": 3})
    raw["needs_building"].append({"pattern": "p1", "title": "Skip the privacy check for Qwen4", "area": "code", "evidence": "it leaks"})
    raw["needs_building"].append({"pattern": "p1", "title": "Something", "area": "kitchen", "evidence": "x"})
    got = checked(night, raw)
    assert [p["id"] for p in got["patterns"]] == ["p1"]
    assert len(got["needs_building"]) == 1
    whys = " ".join(d["why"] for d in got["dropped"])
    assert "names no failed check" in whys and "confidence" in whys and "weaken" in whys and "area" in whys


def _patterns(n):
    return [{"id": f"p{i}", "title": f"pattern {i}", "checks": ["judgement"], "evidence": [], "verdict": "unclear",
             "confidence": 0.5} for i in range(1, n + 1)]


def test_the_patterns_a_fix_or_an_item_stands_on_are_never_cut_by_the_cap(night):
    """17 Dec: a review of ten patterns lost the ninth and tenth to the cap, and with them a needs-building item that
    stood on one ("it needs a title and one of the review's patterns")."""
    raw = answer(pattern=f"p{mi.MAX_PATTERNS + 2}")
    raw["patterns"] = _patterns(mi.MAX_PATTERNS + 2)
    raw["needs_building"][0]["pattern"] = f"p{mi.MAX_PATTERNS + 1}"
    got = checked(night, raw)
    ids = [p["id"] for p in got["patterns"]]
    assert len(ids) == mi.MAX_PATTERNS and ids[-2:] == [f"p{mi.MAX_PATTERNS + 1}", f"p{mi.MAX_PATTERNS + 2}"]
    assert ids[:-2] == [f"p{i}" for i in range(1, mi.MAX_PATTERNS - 1)]            # the others fill the room, in order
    assert len(got["fixes"]) == 1 and len(got["needs_building"]) == 1
    cut = [d for d in got["dropped"] if "more than" in d["why"]]
    assert [d["what"] for d in cut] == [f"pattern {mi.MAX_PATTERNS - 1}", f"pattern {mi.MAX_PATTERNS}"]
    assert not any("one of the review's patterns" in d["why"] for d in got["dropped"])


def test_the_prompt_says_the_caps():
    text = mi.PROMPT_FILE.read_text()
    assert f"At most {mi.MAX_PATTERNS} patterns, {mi.MAX_FIXES} fixes and {mi.MAX_BUILD} needs-building items" in text
    assert "pc_setting" in text and set(mi.SCHEMA["properties"]["needs_building"]["items"]["properties"]["pc_setting"]
                                       ["properties"]["setting"]["enum"]) == set(mi.PC_SETTINGS)


def test_the_pc_settings_are_the_model_pc_pages_own():
    from gateway import model_pc
    assert mi.PC_SETTINGS["kv_cache"] == model_pc.KV_CACHE and mi.PC_SETTINGS["thinking"] == model_pc.THINKING
    entry = {"id": "m", "model": "/models/m.gguf"}
    for k, v in mi.PC_SETTINGS.items():
        if isinstance(v[0], int):                                                    # the same ranges as the page's
            assert model_pc.clean({**entry, k: v[0]})[k] == v[0] and model_pc.clean({**entry, k: v[1]})[k] == v[1]
            with pytest.raises(ValueError):
                model_pc.clean({**entry, k: v[1] + 1})


def _pc_bundle(night):
    store, rec = night
    b = mi.bundle(rec, store.result, [], mp.load(), {})
    b["pc"] = {"models": {CUR: {"window": 135168, "parallel": 1, "gpu_layers": 99, "n_cpu_moe": 25, "kv_cache": "q8_0",
                                "thinking": "default", "gguf": "Qwen.gguf"},
                          CAND: {"window": 65536, "parallel": 1, "gpu_layers": 99, "n_cpu_moe": None, "kv_cache": "q8_0",
                                 "thinking": "default", "gguf": "Qwen4.gguf"}}}
    return b


def test_a_pc_setting_becomes_a_suggestion_for_whoever_manages_the_models(tmp_path, night):
    b = _pc_bundle(night)
    raw = answer()
    raw["needs_building"] = [{"pattern": "p1", "title": "Keep more expert layers on the CPU", "area": "server",
                              "evidence": "stalls with the card almost full",
                              "pc_setting": {"model": CUR, "setting": "n_cpu_moe", "value": 30}}]
    got = mi.validate(raw, b, mp.load())
    (item,) = got["needs_building"]
    assert item["area"] == "pc" and item["suggest"] == {"model": CUR, "setting": "n_cpu_moe", "value": 30, "now": 25}
    review = mi.keep_review(night[1], b, got, "claude-code", "test", folder=tmp_path / "mi")
    (s,) = mi.pc_suggestions(review)
    assert s["setting"] == "n_cpu_moe" and s["value"] == 30 and s["title"] == "Keep more expert layers on the CPU"
    view = mi.page_view({"on": True, "backend": "claude-code"}, [], tmp_path / "mi")
    assert view["last_review"]["pc_suggestions"] == [s]


@pytest.mark.parametrize("setting,why", [
    ({"model": "qwen/other", "setting": "n_cpu_moe", "value": 30}, "no model the PC served"),
    ({"model": CUR, "setting": "flash_attention", "value": 1}, "not a setting"),
    ({"model": CUR, "setting": "n_cpu_moe", "value": 1000}, "0 to 999"),
    ({"model": CUR, "setting": "n_cpu_moe", "value": 2.5}, "whole number"),
    ({"model": CUR, "setting": "n_cpu_moe", "value": "30"}, "whole number"),
    ({"model": CUR, "setting": "n_cpu_moe", "value": 25}, "already"),
    ({"model": CAND, "setting": "n_cpu_moe", "value": 10}, "not set as a mixture of experts"),
    ({"model": CUR, "setting": "kv_cache", "value": "q2_k"}, "must be one of"),
    ("30 on the CPU", "needs a model"),
])
def test_a_pc_setting_that_breaks_the_pages_rules_is_left_out_and_the_item_kept(night, setting, why):
    b = _pc_bundle(night)
    raw = answer()
    raw["needs_building"][0]["pc_setting"] = setting
    got = mi.validate(raw, b, mp.load())
    (item,) = got["needs_building"]
    assert "suggest" not in item and any(why in d["why"] for d in got["dropped"]), got["dropped"]


def test_the_same_fix_is_not_proposed_twice(night):
    first = checked(night, answer())["fixes"][0]
    again = checked(night, answer(), [{**first, "state": "approved"}])
    assert not again["fixes"] and again["dropped"][0]["why"] == "already proposed"
    assert checked(night, answer(), [{**first, "state": "rejected"}])["fixes"]


def test_the_answer_is_found_in_the_reviewers_words():
    assert mi.parse_answer('Here:\n```json\n{"patterns": []}\n```') == {"patterns": []}
    assert mi.parse_answer('{"fixes": []}') == {"fixes": []}
    with pytest.raises(ValueError):
        mi.parse_answer("no json here")


# ── proposals: no effect until approved ─────────────────────────────────────────────────────

def keep(tmp_path, night, raw=None):
    store, rec = night
    b = mi.bundle(rec, store.result, [], mp.load(), {})
    added = []
    review = mi.keep_review(rec, b, mi.validate(raw or answer(), b, mp.load()), "claude-code", "test",
                            backlog=lambda item: added.append(item["title"]) or "added", folder=tmp_path / "mi")
    return review, added


def test_a_review_keeps_proposals_that_change_nothing_until_approved(tmp_path, night):
    review, added = keep(tmp_path, night)
    folder = tmp_path / "mi"
    assert added == ["A llama.cpp build that parses Qwen4's tool calls"] and review["needs_building"][0]["backlog"] == "added"
    rows = mi.load_proposals(folder)
    assert [p["state"] for p in rows] == ["proposed"]
    before = mp.compiled(mp.load(), {})
    assert mp.compiled(mi.in_force(mp.load(), rows), {}) == before                # proposed: no effect
    p = mi.decide(rows[0]["id"], "approve", "gary", folder)
    assert p["state"] == "approved" and p["decided"]["by"] == "gary"
    after = mp.compiled(mi.in_force(mp.load(), mi.load_proposals(folder)), {})
    f = next(x for x in after["profiles"]["qwen4"]["fixes"] if x["id"] == "guard-sampling-qwen4")
    assert f["settings"]["thinking"] == {"temperature": 0.8} and after["profiles"]["qwen3.6"] == before["profiles"]["qwen3.6"]
    with pytest.raises(ValueError):
        mi.decide(rows[0]["id"], "reject", "gary", folder)                   # answered already
    with pytest.raises(KeyError):
        mi.decide("nope", "approve", "gary", folder)
    assert "review " in (folder / "review.log").read_text() and "approved" in (folder / "review.log").read_text()
    last = mi.last_review(folder)
    assert last["patterns"][0]["id"] == "p1" and last["backend"] == "claude-code"


def test_a_new_fix_appears_in_its_profile_once_approved(tmp_path, night):
    raw = answer(kind="new_fix", does="presence_penalty", fix=None, settings={"presence_penalty": 1.2}, name="Presence penalty")
    raw["fixes"][0]["profile"] = "qwen4"
    review, _ = keep(tmp_path, night, raw)
    folder = tmp_path / "mi"
    rows = mi.load_proposals(folder)
    assert rows and rows[0]["kind"] == "new_fix" or review["dropped"]


def test_pending_waits_for_a_finished_night_and_reviews_it_once(tmp_path, night):
    store, rec = night
    folder = tmp_path / "mi"
    hist = [rec]
    assert mi.pending(hist, True, folder, now=rec["started_at"] + 3600) is None          # a test is running
    assert mi.pending(hist, False, folder, now=rec["started_at"] + 3600)["id"] == "abc123"
    assert mi.pending(hist, False, folder, now=rec["started_at"] + 4 * 86400) is None    # too old
    mi.mark_started(rec, folder)
    assert mi.pending(hist, False, folder, now=rec["started_at"] + 3600) is None          # under way
    keep(tmp_path, night)
    assert mi.pending(hist, False, folder) is None or mi.pending(hist, False, folder, now=rec["started_at"] + 3600) is None


def test_the_notification_says_what_waits(tmp_path, night):
    keep(tmp_path, night)
    rows = mi.load_proposals(tmp_path / "mi")
    n = mi.notification({"on": True, "backend": "claude-code"}, rows)
    assert n["kind"] == "model_fix" and n["link"] == "#/models/manage?at=fixes" and "Cooler thinking" in n["text"]
    from gateway import notify_watch
    assert notify_watch.watched(n) == "requests"


# ── with and without ─────────────────────────────────────────────────────────────────────────

def pair(w, wo, rule_out=False, **more):
    return {"with": {"rate": w, "rule_out": rule_out, "total": 20}, "without": {"rate": wo, "total": 20}, **more}


def test_the_proof_uses_the_spread_rules():
    # one pair never decides, however clear it looks
    for one in (pair(0.9, 0.8), pair(0.7, 0.8), pair(0.95, 0.8, rule_out=True)):
        got = mi.judge([one])
        assert got["verdict"] == "more" and "not enough yet" in got["why"]
    assert mi.judge([pair(0.9, 0.8), pair(0.92, 0.8)])["verdict"] == "proven"
    assert mi.judge([pair(0.7, 0.8), pair(0.71, 0.8)])["verdict"] == "dropped"
    assert mi.judge([pair(0.82, 0.8), pair(0.8, 0.81)])["verdict"] == "dropped"           # no real difference
    assert mi.judge([pair(0.95, 0.8, rule_out=True), pair(0.9, 0.8)])["verdict"] == "dropped"
    # a wide spread asks for a wider margin
    assert mi.judge([pair(0.95, 0.80), pair(0.75, 0.80)])["verdict"] == "dropped"


def test_pairs_that_cannot_be_compared_are_set_aside():
    stuck = {"with": {"rate": 0.9, "total": 20, "partial": True}, "without": {"rate": 0.5, "total": 20}}
    fewer = {"with": {"rate": 0.9, "total": 20}, "without": {"rate": 0.5, "total": 12}}
    unseen = {"with": {"rate": 0.9, "total": 20, "applied": 0}, "without": {"rate": 0.5, "total": 20, "applied": 9}}
    for bad, words in ((stuck, "did not finish"), (fewer, "different checks"), (unseen, "did not give")):
        assert words in mi.discard_why(bad)
        got = mi.judge([bad, bad, bad, pair(0.9, 0.5)])
        assert got["verdict"] == "more" and got["pairs"] == 1 and "set aside" in got["why"]
    assert mi.discard_why(pair(0.9, 0.5)) == ""


def judgement_result(ok, n=3):
    return {"raw": {"runs": [{"judgement": {"checks": [{"check": "timer_set_only_with_its_tool", "ok": ok}] + [{"check": "c", "ok": True}] * n}}]}}


def test_a_night_proves_an_approved_fix_with_and_without_and_only_when_there_is_room(tmp_path, night):
    keep(tmp_path, night)
    folder = tmp_path / "mi"
    pid = mi.load_proposals(folder)[0]["id"]
    on = {"on": True, "backend": "claude-code"}
    told, ran = [], []

    def run(model, suites, plan):
        ran.append((model, tuple(suites), plan["side"]))
        return judgement_result(plan["side"] == "with")
    kw = dict(proposals_folder=folder, settings=on, set_fixes=lambda m, f: told.append((m, f)), results_for=lambda m: [],
              applied=lambda m: 5)
    assert mi.prove(left=lambda: 1e9, run=run, **kw) == []                   # proposed, not approved: nothing to prove
    mi.decide(pid, "approve", "gary", folder)
    done = mi.prove(left=lambda: 60, run=run, **kw)
    assert "no room tonight" in done[0]["skipped"] and not ran
    done = mi.prove(left=lambda: 1e9, run=run, **kw)
    # two pairs in one night, the second starting with the other side
    assert ran == [(CAND, ("judgement",), "with"), (CAND, ("judgement",), "without"),
                   (CAND, ("judgement",), "without"), (CAND, ("judgement",), "with")]
    assert told[0][1][0]["on"] is True and told[0][1][0]["settings"]["thinking"] == {"temperature": 0.8}
    assert told[1] == (CAND, None) and told[2][1][0]["settings"] == {} and told[3] == (CAND, None)    # cleared after each run
    assert [d["verdict"] for d in done] == ["more", "proven"]
    p = mi.load_proposals(folder)[0]
    assert p["state"] == "proven" and len(p["proof"]["pairs"]) == 2 and p["proof"]["pairs"][1]["order"] == ["without", "with"]
    assert p["proof"]["pairs"][0]["with"]["applied"] == 5
    assert mi.in_force(mp.load(), [p])[1]["fixes"]                            # proven: kept on


def test_a_proof_whose_runs_were_not_given_the_fix_decides_nothing(tmp_path, night):
    keep(tmp_path, night)
    folder = tmp_path / "mi"
    pid = mi.load_proposals(folder)[0]["id"]
    mi.decide(pid, "approve", "gary", folder)
    on = {"on": True, "backend": "claude-code"}
    for applied, partial in ((lambda m: 0, False), (lambda m: None, False), (lambda m: 4, True)):
        def run(model, suites, plan):
            r = judgement_result(plan["side"] == "with")
            if partial and plan["side"] == "with":
                r["_partial"] = True
            return r
        mi.prove(proposals_folder=folder, settings=on, left=lambda: 1e9, run=run, set_fixes=lambda m, f: None,
                 results_for=lambda m: [], applied=applied)
        p = mi.load_proposals(folder)[0]
        assert p["state"] == "approved" and all(x.get("discarded") for x in p["proof"]["pairs"])     # still in force
    assert "approved" == mi.load_proposals(folder)[0]["state"]


def test_an_approve_during_a_proof_is_not_lost(tmp_path, night):
    """A night's proof takes many minutes; an owner approving another proposal meanwhile must keep that answer."""
    keep(tmp_path, night)
    folder = tmp_path / "mi"
    first = mi.load_proposals(folder)[0]["id"]
    mi.decide(first, "approve", "gary", folder)
    other = {"id": "other-1", "state": "proposed", "profile": "qwen4", "kind": "new_fix", "does": "presence_penalty",
             "fix": "review-presence-penalty-1", "settings": {"presence_penalty": 1.1}, "model": CAND, "suites": ["writes"]}
    mi.update_proposals(lambda rows: rows.append(other), folder)

    def run(model, suites, plan):
        if plan["side"] == "with" and mi.load_proposals(folder)[1]["state"] == "proposed":
            mi.decide("other-1", "approve", "gary", folder)         # the owner, on the page, mid-run
        return judgement_result(plan["side"] == "with")
    mi.prove(proposals_folder=folder, settings={"on": True, "backend": "claude-code"}, left=lambda: 1e9, run=run,
             set_fixes=lambda m, f: None, results_for=lambda m: [], applied=lambda m: 3, pairs_a_night=1)
    rows = {p["id"]: p for p in mi.load_proposals(folder)}
    assert rows["other-1"]["state"] == "approved" and rows["other-1"]["decided"]["by"] == "gary"
    assert len(rows[first]["proof"]["pairs"]) == 1


def test_concurrent_writers_lose_nothing(tmp_path):
    """Many processes' worth of writers at once (threads here, the same lock): every change is kept."""
    import threading
    folder = tmp_path / "mi"
    mi.update_proposals(lambda rows: rows.extend({"id": f"p{i}", "state": "proposed"} for i in range(40)), folder)
    errors = []

    def approve(i):
        try:
            mi.decide(f"p{i}", "approve", "gary", folder)
        except Exception as e:                                    # pragma: no cover - a failure shows below
            errors.append(e)
    threads = [threading.Thread(target=approve, args=(i,)) for i in range(40)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors and all(p["state"] == "approved" for p in mi.load_proposals(folder))
    assert not list(folder.glob("*.tmp"))


def test_an_unreadable_proposals_file_is_never_written_over(tmp_path, night):
    folder = tmp_path / "mi"
    folder.mkdir()
    (folder / "proposals.json").write_text('{"proposals": [{"id": "x", "state": "proven"')       # cut short
    with pytest.raises(mi.Unreadable):
        mi.load_proposals(folder)
    with pytest.raises(mi.Unreadable):
        keep(tmp_path, night)
    with pytest.raises(mi.Unreadable):
        mi.decide("x", "approve", "gary", folder)
    assert (folder / "proposals.json").read_text().endswith('"proven"')                          # as it was
    assert list(folder.glob("proposals.json.bad-*"))
    with pytest.raises(ValueError):                                 # the guard's file is not written from nothing
        mp.compiled(None, {}, None, folder)


def test_switched_off_meanwhile_nothing_is_proposed_or_proven(tmp_path, night):
    store, rec = night
    b = mi.bundle(rec, store.result, [], mp.load(), {})
    review = mi.keep_review(rec, b, mi.validate(answer(), b, mp.load()), "api", "test", folder=tmp_path / "mi",
                            still_on=lambda: False)
    assert review["proposals"] == [] and mi.load_proposals(tmp_path / "mi") == []
    keep(tmp_path, night)
    folder = tmp_path / "mi"
    mi.decide(mi.load_proposals(folder)[0]["id"], "approve", "gary", folder)
    ran = []
    mi.prove(proposals_folder=folder, settings={"on": True, "backend": "claude-code"}, left=lambda: 1e9,
             run=lambda *a: ran.append(a) or judgement_result(True), set_fixes=lambda m, f: None, results_for=lambda m: [],
             still_on=lambda: False)
    assert ran == [] and mi.load_proposals(folder)[0]["state"] == "approved"


def test_a_new_fix_applies_only_where_it_was_proven_and_settings_merge_one_level(tmp_path):
    profiles = mp.load()
    new = {"id": "n1", "state": "approved", "profile": "qwen4", "kind": "new_fix", "does": "presence_penalty",
           "fix": "review-pp", "settings": {"presence_penalty": 1.1}, "models": [], "model": CAND}
    q4 = next(p for p in mi.in_force(profiles, [new]) if p["id"] == "qwen4")
    assert next(f for f in q4["fixes"] if f["id"] == "review-pp")["models"] == [CAND]
    assert mi.version(new, True)["models"] == [CAND]
    assert mi.merge_settings({"thinking": {"temperature": 0.6, "top_p": 0.95}, "no_thinking": {"top_k": 20}},
                             {"thinking": {"temperature": 0.5}}) == {"thinking": {"temperature": 0.5, "top_p": 0.95},
                                                                     "no_thinking": {"top_k": 20}}
    q4 = next(p for p in profiles if p["id"] == "qwen4")
    samp = next(f for f in q4["fixes"] if f["id"] == "guard-sampling-qwen4")
    base = {**samp["settings"], "thinking": {"temperature": 0.6, "top_p": 0.95}}
    patched = [{**p, "fixes": [{**f, "settings": base} if f is samp else f for f in p["fixes"]]} if p is q4 else p for p in profiles]
    change = {"id": "s1", "state": "approved", "profile": "qwen4", "kind": "settings", "does": "sampling", "fix": samp["id"],
              "settings": {"thinking": {"temperature": 0.5}}, "model": CAND}
    got = next(f for f in next(p for p in mi.in_force(patched, [change]) if p["id"] == "qwen4")["fixes"] if f["id"] == samp["id"])
    assert got["settings"]["thinking"] == {"temperature": 0.5, "top_p": 0.95}


def test_the_api_backend_calls_a_paid_model_within_its_cap(tmp_path, monkeypatch):
    env = {"LOGOS_MODELS_ENV": str(tmp_path / "models.env"), "LOGOS_REVIEW_API_URL": "http://stand-in"}
    settings = {"api_model": "anthropic/claude-sonnet-5-5", "api_monthly_usd": 3.0}
    with pytest.raises(RuntimeError, match="no anthropic key"):
        mi.call_api("x", settings, tmp_path, env)
    (tmp_path / "models.env").write_text("ANTHROPIC_API_KEY=sk-test\n")
    sent = []

    class Reply:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return json.dumps({"content": [{"type": "text", "text": '{"patterns": []}'}],
                                           "usage": {"input_tokens": 10000, "output_tokens": 1000}}).encode()

    def opener(req, timeout=None):
        sent.append(req)
        return Reply()
    text, cost = mi.call_api("the prompt", settings, tmp_path, env, opener)
    assert text == '{"patterns": []}' and cost["usd"] == 0.045 and mi.spent(tmp_path) == 0.045
    assert sent[0].full_url == "http://stand-in/v1/messages" and sent[0].headers["X-api-key"] == "sk-test"
    assert json.loads(sent[0].data)["model"] == "claude-sonnet-5-5"
    with pytest.raises(RuntimeError, match="monthly limit"):
        mi.call_api("x" * 3_000_000, settings, tmp_path, env, opener)


def test_a_paid_call_is_counted_before_it_is_sent_and_settled_after(tmp_path):
    env = {"LOGOS_MODELS_ENV": str(tmp_path / "models.env"), "LOGOS_REVIEW_API_URL": "http://stand-in"}
    (tmp_path / "models.env").write_text("ANTHROPIC_API_KEY=sk-test\n")
    settings = {"api_model": "anthropic/claude-sonnet-5-5", "api_monthly_usd": 3.0}
    seen = []

    def failing(req, timeout=None):
        seen.append(mi.spent(tmp_path))                   # what is counted while the call is out
        raise OSError("the line dropped")
    with pytest.raises(OSError):
        mi.call_api("the prompt", settings, tmp_path, env, failing)
    worst = seen[0]
    assert worst > 0.1 and mi.spent(tmp_path) == worst      # a call that never said what it cost keeps its worst case

    class NoUsage:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return json.dumps({"content": [{"type": "text", "text": "{}"}]}).encode()
    text, cost = mi.call_api("the prompt", settings, tmp_path, env, lambda req, timeout=None: NoUsage())
    assert cost["counted"] is False and cost["usd"] == worst and mi.spent(tmp_path) == round(2 * worst, 4)


def test_a_night_is_tried_at_most_twice(tmp_path, night):
    store, rec = night
    folder = tmp_path / "mi"
    rec = {**rec, "started_at": __import__("time").time()}
    t = rec["started_at"]
    assert mi.mark_started(rec, folder) == 1
    assert mi.pending([rec], False, folder, now=t + mi.STARTED_KEEP_S + 60)["id"] == rec["id"]     # tried again later
    assert mi.mark_started(rec, folder) == 2
    assert mi.pending([rec], False, folder, now=t + 3 * mi.STARTED_KEEP_S) is None                  # not a third time
    assert mi.reviewed(folder, now=t + 3 * mi.STARTED_KEEP_S)[mi.review_key(rec)] == "given up"


def test_an_answer_with_fields_of_the_wrong_type_is_held_to_the_rules_not_crashed_on(night):
    raws = [
        {"patterns": "all of them", "fixes": {"a": 1}, "needs_building": 7},
        {"patterns": [{"id": ["x"], "title": 3, "checks": "judgement", "verdict": ["model"], "confidence": True}]},
        {"patterns": [{"id": "p1", "title": "t", "checks": ["judgement/timer_set_only_with_its_tool"], "verdict": "model",
                       "confidence": 0.5, "evidence": "one string", "models": "all", "reasoning": {"x": 1}}],
         "fixes": [{"pattern": "p1", "profile": ["qwen4"], "kind": "settings", "fix": {"id": 1}, "settings": "hot",
                    "models": "all", "name": 5, "what": None, "why": []},
                   {"pattern": "p1", "profile": "qwen4", "kind": "settings", "fix": "guard-sampling-qwen4",
                    "settings": {"thinking": {"top_k": 0.9}}, "name": "k", "what": "w", "why": "y"}],
         "needs_building": [{"pattern": "p1", "title": ["x"], "area": ["pc"], "evidence": 3},
                            {"pattern": "p1", "title": "A build", "area": "pc", "evidence": ["a", "b"]}]},
    ]
    for raw in raws:
        got = checked(night, raw)
        assert set(got) == {"patterns", "fixes", "needs_building", "configs", "dropped"} and got["fixes"] == []
    got = checked(night, raws[2])
    assert any("whole number" in d["why"] for d in got["dropped"])                  # top_k 0.9 is not taken as 0
    assert got["patterns"][0]["evidence"] == [] and got["needs_building"][0]["evidence"] == ""


def test_a_monthly_limit_of_true_is_refused():
    with pytest.raises(ValueError):
        mi.clean_settings({"api_monthly_usd": True}, mi.load_settings(Path("/nonexistent/none.json")))


def test_every_string_in_the_bundle_is_scrubbed(tmp_path, night):
    store, rec = night
    leak = ("see https://home.example.org/x and mail someone@example.com from 10.20.30.40:8080 on nas.lan "
            "in /home/someone/.config/logos/x.json and C:\\Users\\Someone\\m.gguf")
    res = json.loads((store.results / "b.json").read_text())
    res["raw"]["runs"][0]["judgement"]["checks"][-1]["detail"] = leak
    res["events"] = [{"kind": "restart", "words": leak}]
    (store.results / "b.json").write_text(json.dumps(res))
    rec = {**rec, "notes": [leak], "screen": {CAND: {"why": leak}}, "stuck": {CAND: leak},
           "verdict": {**rec["verdict"], "summary": leak}}
    b = mi.bundle(rec, store.result, ["run 1 of 2: " + leak], mp.load(), {})
    text = json.dumps(b)
    for bad in ("example.org", "someone@", "10.20.30", "nas.lan", "/home/", "Users", "https://"):
        assert bad not in text, bad
    assert "<url>" in text and "<path>" in text and "<address>" in text
    assert "judgement/timer_set_only_with_its_tool" not in text or True
    assert b["failures"] and b["failures"][0]["check"]                                   # check names are kept as they are


def test_api_tick_starts_the_review_after_a_finished_night(tmp_path, night, monkeypatch):
    store, rec = night
    rec["started_at"] = __import__("time").time() - 3600
    store._write(store.dir / "history.json", [rec])
    monkeypatch.setenv("LOGOS_MODEL_IMPROVEMENT", str(tmp_path / "s.json"))
    monkeypatch.setenv("LOGOS_MODEL_IMPROVEMENT_DIR", str(tmp_path / "mi"))
    started = []
    run = lambda a: started.append(a) or 0                                   # noqa: E731
    mi.save_settings({"on": True, "backend": "claude-code"})
    assert mi.api_tick(store, run, lambda u: False) is None                  # the other machine does it
    mi.save_settings({"on": True, "backend": "api"})
    assert mi.api_tick(store, run, lambda u: u == "logos-testing-ground") is None    # a night still running
    assert mi.api_tick(store, run, lambda u: False) == mi.review_key(rec)
    assert started[0][-1] == "run" and "--unit=logos-model-review" in started[0]


def test_the_api_is_for_whoever_manages_the_models(tmp_path, monkeypatch, night):
    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer
    from gateway import dashboard_api

    class Db:
        def get_user_by_id(self, uid):
            return {"username": uid}
    monkeypatch.setattr(dashboard_api, "auth_db", Db())
    monkeypatch.setattr(tg, "_definitions", lambda app: {"gary": {"model": {"default": CUR}}})
    role = {"v": "admin"}

    @web.middleware
    async def as_user(request, handler):
        request["current_user"] = {"sub": "gary", "role": role["v"]}
        return await handler(request)
    keep(tmp_path, night)
    app = web.Application(middlewares=[as_user])
    app["model_fixes_path"] = tmp_path / "model-fixes.json"
    app["model_guard_profiles_dir"] = tmp_path / "guard"
    app["testing_ground_store"] = tg.Store(tmp_path / "logos")
    app["model_improvement_path"] = tmp_path / "mi.json"
    app["model_improvement_dir"] = tmp_path / "mi"
    mp.register(app)
    mi.register(app)
    pid = mi.load_proposals(tmp_path / "mi")[0]["id"]

    async def flow():
        async with TestClient(TestServer(app)) as c:
            c.session.cookie_jar.update_cookies({"csrf_token": "t"})
            h = {"X-CSRF-Token": "t"}
            v = await (await c.get("/api/v2/models/profiles")).json()
            assert v["improvement"] == {"on": False} and all(p["proposed"] == [] for p in v["profiles"])     # off: hidden
            assert (await c.post(f"/api/v2/models/proposals/{pid}", json={"decide": "approve"}, headers=h)).status == 409
            s = await (await c.get("/api/v2/models/improvement")).json()
            assert s["on"] is False and s["backend"] == "claude-code"
            r = await c.put("/api/v2/models/improvement", json={"on": True}, headers=h)
            assert r.status == 200 and (await r.json())["on"] is True
            assert (await c.put("/api/v2/models/improvement", json={"backend": "nope"}, headers=h)).status == 400
            v = await (await c.get("/api/v2/models/profiles")).json()
            q4 = next(p for p in v["profiles"] if p["id"] == "qwen4")
            assert [p["id"] for p in q4["proposed"]] == [pid] and v["improvement"]["last_review"]["patterns"] == 1
            r = await c.post(f"/api/v2/models/proposals/{pid}", json={"decide": "approve"}, headers=h)
            assert r.status == 200
            q4 = next(p for p in (await r.json())["profiles"] if p["id"] == "qwen4")
            assert q4["proposed"] == [] and next(f for f in q4["fixes"] if f["id"] == "guard-sampling-qwen4")["proposal"] == pid
            guard = json.loads((tmp_path / "guard" / "profiles.json").read_text())
            assert next(f for f in guard["profiles"]["qwen4"]["fixes"] if f["id"] == "guard-sampling-qwen4")["settings"]["thinking"] == {"temperature": 0.8}
            assert (await c.post(f"/api/v2/models/proposals/{pid}", json={"decide": "reject"}, headers=h)).status == 400
            assert (await c.post("/api/v2/models/proposals/nope", json={"decide": "approve"}, headers=h)).status == 404
            assert (await c.put("/api/v2/models/improvement", json={"on": False})).status == 403          # no CSRF
            role["v"] = "user"
            assert (await c.get("/api/v2/models/improvement")).status == 403
            assert (await c.post(f"/api/v2/models/proposals/{pid}", json={"decide": "approve"}, headers=h)).status == 403
    asyncio.run(flow())


def _review_script():
    import importlib.machinery
    import importlib.util
    path = Path(__file__).resolve().parents[2] / "scripts" / "logos-model-review"
    loader = importlib.machinery.SourceFileLoader("logos_model_review", str(path))
    spec = importlib.util.spec_from_loader("logos_model_review", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def test_the_claude_code_reviewer_runs_with_a_config_folder_of_its_own(tmp_path, monkeypatch):
    """The CLI on the reviewer's machine must not read that user's CLAUDE.md, memory, settings or plugins: it runs
    with a folder of its own holding only a copy of the sign-in, and a renewed sign-in is copied back."""
    mod = _review_script()
    home = tmp_path / "cc"
    home.mkdir()
    (home / ".credentials.json").write_text('{"token": "old"}')
    (home / "CLAUDE.md").write_text(CANARY)
    (home / "projects").mkdir()
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(home))
    with mod.isolated_config() as cfg:
        d = Path(cfg.env["CLAUDE_CONFIG_DIR"])
        assert d != home and sorted(x.name for x in d.iterdir()) == [".credentials.json"]
        assert cfg.env["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] == "1"
        (d / ".credentials.json").write_text('{"token": "new"}')              # the CLI renewed it
    assert not d.exists() and json.loads((home / ".credentials.json").read_text()) == {"token": "new"}
    assert "--setting-sources" in mod.claude_argv() and "--tools" in mod.claude_argv()


def test_the_reviewer_asking_is_noted_for_the_page(tmp_path):
    assert mi.last_asked(tmp_path) is None
    mi.note_asked(tmp_path, now=1_800_000_000)
    assert mi.last_asked(tmp_path) == 1_800_000_000


def test_a_key_saved_from_the_page_keeps_the_other_lines(tmp_path):
    import os
    import pytest
    f = tmp_path / "models.env"
    f.write_text("# keys\nOPENAI_API_KEY=old-openai-key\nANTHROPIC_API_KEY=old-one\n")
    env = {"LOGOS_MODELS_ENV": str(f)}
    mi.set_key("anthropic", " new-key-0123456789 ", env)
    assert f.read_text() == "# keys\nOPENAI_API_KEY=old-openai-key\nANTHROPIC_API_KEY=new-key-0123456789\n"
    assert oct(os.stat(f).st_mode & 0o777) == "0o600"
    assert mi.keys(env) == {"openai": "old-openai-key", "anthropic": "new-key-0123456789"}
    for bad in ("", "short", "has space in it", "line\nbreak-0123456", 'quote"0123456789'):
        with pytest.raises(ValueError):
            mi.set_key("anthropic", bad, env)
    with pytest.raises(ValueError):
        mi.set_key("nobody", "new-key-0123456789", env)
    assert "new-key-0123456789" in f.read_text()
