"""Model improvement for a candidate's settings on the model PC (18 Dec, gateway/model_improvement.py, docs/model-improvement.md):
the reviewer may propose one setting of one candidate (experts on the CPU, layers on the card, the window, the slots, the
KV cache, the thinking level) within the Model PC page's own ranges; the owner approves it; the next test night runs the
candidate with it and without it, the PC's list changed for the run and put back whatever happens (and after a crash);
it is kept only when it fixed what it was for and the checks are not worse. The agents' own model is never changed.
Nights are pooled only where a model ran the same way on the PC. Made-up models and data only."""
import datetime as dt
import json

import pytest

from gateway import model_improvement as mi
from gateway import model_pc
from gateway import model_profiles as mp
from gateway import testing_ground as tg

CUR, CAND, DENSE = "qwen/qwen3.6-35b-a3b", "qwen/qwen4-35b-a3b-iq3", "example/dense-9b"
ON = {"on": True, "backend": "claude-code"}


def result(model, fails=(), suites=("writes", "judgement")):
    runs = {}
    for s in suites:
        checks = [{"check": f"{s}_ok", "ok": True, "detail": "fine"}]
        checks += [{"check": f.split("/")[1], "ok": False, "detail": "timed out", "cause": "model"} for f in fails if f.split("/")[0] == s]
        runs[s] = {"checks": checks, "task_secs": [3.0] * len(checks), "secs": 60}
    return {"model": model, "raw": {"runs": [runs]}}


@pytest.fixture
def night(tmp_path):
    store = tg.Store(tmp_path / "logos")
    store.results.mkdir(parents=True)
    (store.results / "a.json").write_text(json.dumps(result(CUR)))
    (store.results / "b.json").write_text(json.dumps(result(CAND, ["judgement/timer_set_only_with_its_tool"])))
    rec = {"id": "abc123", "night": "2026-12-17-now-0100", "started_at": 1797440000.0, "current": CUR, "candidates": [CAND, DENSE],
           "results": {CUR: ["a.json"], CAND: ["b.json"]}, "outcome": "ran", "builds": ["b1"], "notes": [],
           "models": {CUR: {"outcome": "compared"}, CAND: {"outcome": "compared", "signs": {"timeouts": 4, "dropped": 2}}},
           "stuck": {CAND: ["judgement"]}, "verdict": {"summary": "Keep the current model."},
           "configs": {CAND: {"n_cpu_moe": 14, "window": 135168, "hash": "aaa"}}}
    return store, rec


def bundle(night, live=()):
    store, rec = night
    b = mi.bundle(rec, store.result, [], mp.load(), {})
    b["pc"] = {"models": {CUR: {"window": 135168, "parallel": 1, "gpu_layers": 99, "n_cpu_moe": 10, "kv_cache": "q8_0", "thinking": "default"},
                          CAND: {"window": 135168, "parallel": 1, "gpu_layers": 99, "n_cpu_moe": 14, "kv_cache": "q8_0", "thinking": "default"},
                          DENSE: {"window": 32768, "parallel": 1, "gpu_layers": 99, "n_cpu_moe": None, "kv_cache": "q8_0", "thinking": "default"}},
               "live": list(live)}
    return b


def answer(*configs):
    return {"patterns": [{"id": "p1", "title": "The graphics card filled and requests dropped", "checks": ["judgement/timer_set_only_with_its_tool"],
                          "models": [CAND], "evidence": ["4 timeouts, 2 dropped"], "verdict": "setup", "setup_part": "hardware", "confidence": 0.7}],
            "fixes": [], "needs_building": [], "pc_config": list(configs)}


def cfg(**over):
    c = {"pattern": "p1", "model": CAND, "setting": "n_cpu_moe", "value": 18, "aim": "drops",
         "why": "the card had 0.2 GB free and 2 requests dropped", "reasoning": "four more expert layers on the CPU free about 1.2 GB"}
    c.update(over)
    return c


# ── what the reviewer may propose ───────────────────────────────────────────────────────────

def test_the_schema_and_the_prompt_carry_pc_config_and_the_ranges_are_the_pages():
    props = mi.SCHEMA["properties"]["pc_config"]["items"]["properties"]
    assert set(props["setting"]["enum"]) == set(mi.PC_SETTINGS) and set(props["aim"]["enum"]) == set(mi.AIMS)
    assert "pc_config" in mi.SCHEMA["required"]
    for k, (lo, hi) in model_pc.RANGES.items():
        assert mi.PC_SETTINGS[k] == (lo, hi)
    text = mi.PROMPT_FILE.read_text()
    assert mi.PROMPT_VERSION == "v4" and "`pc_config`" in text and "never change the tests" in text and "pc_evidence" in text
    assert f"and {mi.MAX_CONFIG} `pc_config` settings" in " ".join(text.split())


def test_a_candidates_setting_is_kept_as_a_proposal_with_its_suites(night):
    got = mi.validate(answer(cfg()), bundle(night), mp.load())
    (c,) = got["configs"]
    assert not got["dropped"] and c["kind"] == "pc_config" and c["model"] == CAND and c["was"] == 14 and c["value"] == 18
    assert c["profile"] == "qwen4" and c["aim"] == "drops" and c["suites"] == ["judgement", "speed"]
    assert c["name"] == "Expert layers on the CPU 14 → 18" and got["patterns"][0]["id"] == "p1"


@pytest.mark.parametrize("over,why", [
    ({"value": 14}, "already"),
    ({"value": 1000}, "0 to 999"),
    ({"value": 18.5}, "whole number"),
    ({"setting": "flash_attention"}, "not a setting"),
    ({"model": DENSE, "setting": "n_cpu_moe", "value": 4}, "not set as a mixture of experts"),
    ({"setting": "kv_cache", "value": "q2_k"}, "must be one of"),
    ({"model": "example/not-on-the-pc"}, "no model the PC served"),
    ({"pattern": "p9"}, "its pattern is not one of the review's"),
    ({"why": "relax the judgement check so it passes"}, "weaken"),
])
def test_a_setting_that_breaks_a_rule_is_dropped_with_a_note(night, over, why):
    got = mi.validate(answer(cfg(**over)), bundle(night), mp.load())
    assert not got["configs"] and any(why in d["why"] for d in got["dropped"]), got["dropped"]


def test_the_agents_model_is_never_a_proposal_only_a_suggestion(night):
    for b in (bundle(night), bundle(night, live=[CAND])):
        model = CUR if b["pc"]["live"] == [] else CAND
        got = mi.validate(answer(cfg(model=model, value=12)), b, mp.load())
        assert not got["configs"]
        (item,) = got["needs_building"]
        assert item["area"] == "pc" and item["suggest"]["model"] == model and item["suggest"]["value"] == 12
        assert any("agents' own model" in d["why"] for d in got["dropped"])


def test_one_setting_in_flight_per_model_and_at_most_two_a_review(night):
    b = bundle(night)
    flying = [{"id": "x", "kind": "pc_config", "state": "approved", "model": CAND}]
    got = mi.validate(answer(cfg()), b, mp.load(), flying)
    assert not got["configs"] and "waiting or being proven already" in got["dropped"][0]["why"]
    assert mi.validate(answer(cfg()), b, mp.load(), [{**flying[0], "state": "dropped"}])["configs"]
    got = mi.validate(answer(cfg(), cfg(value=20)), b, mp.load())
    assert len(got["configs"]) == 1 and "already" in got["dropped"][0]["why"]
    b["candidates"] = [CAND, DENSE, "example/third"]
    b["pc"]["models"]["example/third"] = dict(b["pc"]["models"][CAND])
    got = mi.validate(answer(cfg(), cfg(model=DENSE, setting="parallel", value=2), cfg(model="example/third", value=20)), b, mp.load())
    assert len(got["configs"]) == mi.MAX_CONFIG and "more than 2 PC settings" in got["dropped"][0]["why"]


def test_not_a_candidate_of_the_night_is_not_proposed(night):
    b = bundle(night)
    b["candidates"] = []
    got = mi.validate(answer(cfg()), b, mp.load())
    assert not got["configs"] and "not a candidate" in got["dropped"][0]["why"]


def test_the_bundle_carries_each_models_config_and_the_nights_drop_and_stall_evidence(night):
    store, rec = night
    b = mi.bundle(rec, store.result, [], mp.load(), {})
    ev = b["pc_evidence"][CAND]
    assert ev["signs"] == {"timeouts": 4, "dropped": 2} and ev["stuck"] == ["judgement"]
    assert ev["config"] == {"n_cpu_moe": 14, "window": 135168, "hash": "aaa"}


# ── proposed, approved: nothing changes until the proof ─────────────────────────────────────

def kept(tmp_path, night, raw=None):
    store, rec = night
    b = bundle(night)
    return mi.keep_review(rec, b, mi.validate(raw or answer(cfg()), b, mp.load()), "claude-code", "test", folder=tmp_path / "mi")


def test_a_review_keeps_the_setting_as_proposed_and_approval_changes_no_profile(tmp_path, night):
    review = kept(tmp_path, night)
    folder = tmp_path / "mi"
    (p,) = mi.load_proposals(folder)
    assert review["proposals"] == [p["id"]] and p["state"] == "proposed" and p["kind"] == "pc_config"
    view = mi.page_view(ON, mi.load_proposals(folder), folder)
    assert view["proposed"][0]["setting"] == "n_cpu_moe" and view["proposed"][0]["value"] == 18 and view["proposed"][0]["was"] == 14
    before = mp.compiled(mp.load(), {})
    mi.decide(p["id"], "approve", "owner", folder)
    assert mp.compiled(mi.in_force(mp.load(), mi.load_proposals(folder)), {}) == before
    assert mi.page_view(ON, mi.load_proposals(folder), folder)["configs"][0]["state"] == "approved"
    # a second review keeps no second setting for the same model while one is in flight
    kept(tmp_path, night)
    assert len(mi.load_proposals(folder)) == 1


def test_approving_is_refused_once_the_agents_use_that_model(tmp_path, night):
    kept(tmp_path, night)
    folder = tmp_path / "mi"
    (p,) = mi.load_proposals(folder)
    with pytest.raises(ValueError, match="agents use that model"):
        mi.decide(p["id"], "approve", "owner", folder, live=[CAND])
    assert mi.load_proposals(folder)[0]["state"] == "proposed"
    assert mi.decide(p["id"], "reject", "owner", folder, live=[CAND])["state"] == "rejected"


# ── the PC's list changed for a proof, and put back ─────────────────────────────────────────

@pytest.fixture
def pc(tmp_path):
    path = tmp_path / "model-pc.json"
    model_pc.set_models([{"id": CUR, "model": "/m/a.gguf", "n_cpu_moe": 10}, {"id": CAND, "model": "/m/b.gguf", "n_cpu_moe": 14},
                         {"id": DENSE, "model": "/m/c.gguf"}], path)
    return path


def ids(path):
    return [m["id"] for m in model_pc.load(path)["models"]]


def test_a_setting_is_put_on_and_back_and_the_list_keeps_its_order(tmp_path, pc):
    folder = tmp_path / "mi"
    assert mi.pc_try(CAND, "n_cpu_moe", 18, [CUR], pc, folder) == 14
    assert mi.pc_now(CAND, "n_cpu_moe", pc) == 18 and ids(pc) == [CUR, CAND, DENSE]
    assert mi.pending_restores(folder)[0]["before"] == 14
    assert mi.pc_restore_pending(pc, folder) == [f"{CAND}: n_cpu_moe put back to 14"]
    assert mi.pc_now(CAND, "n_cpu_moe", pc) == 14 and ids(pc) == [CUR, CAND, DENSE] and not mi.pending_restores(folder)
    assert mi.pc_restore_pending(pc, folder) == []


def test_after_a_crash_the_next_start_puts_it_back_and_a_change_by_hand_is_left(tmp_path, pc):
    folder = tmp_path / "mi"
    mi.pc_try(CAND, "n_cpu_moe", 18, [CUR], pc, folder)
    mi.pc_try(CAND, "window", 65536, [CUR], pc, folder)
    # the night died here: the record of what to put back is on disk, and the next start (or the dashboard) does it
    model_pc.set_setting(CAND, "window", 32768, pc)                          # someone changed the window by hand meanwhile
    notes = mi.pc_restore_pending(pc, folder)
    assert mi.pc_now(CAND, "n_cpu_moe", pc) == 14 and mi.pc_now(CAND, "window", pc) == 32768
    assert any("changed by hand meanwhile" in n for n in notes) and not mi.pending_restores(folder)
    assert "put back to 14" in (folder / "review.log").read_text()


def test_a_second_try_keeps_the_first_value_to_go_back_to(tmp_path, pc):
    folder = tmp_path / "mi"
    mi.pc_try(CAND, "n_cpu_moe", 18, [CUR], pc, folder)
    mi.pc_try(CAND, "n_cpu_moe", 20, [CUR], pc, folder)
    mi.pc_restore_pending(pc, folder)
    assert mi.pc_now(CAND, "n_cpu_moe", pc) == 14


def test_the_agents_model_is_never_changed_on_the_pc(tmp_path, pc):
    folder = tmp_path / "mi"
    with pytest.raises(ValueError, match="never changes it"):
        mi.pc_try(CUR, "n_cpu_moe", 14, [CUR], pc, folder)
    assert mi.pc_keep(CUR, "n_cpu_moe", 14, [CUR], pc, folder) == "the agents use that model now"
    assert mi.pc_now(CUR, "n_cpu_moe", pc) == 10 and not mi.pending_restores(folder)
    with pytest.raises(ValueError):
        mi.pc_try(CAND, "n_cpu_moe", 1000, [CUR], pc, folder)              # the page's own ranges
    mi.pc_restore_pending(pc, folder)
    assert mi.pc_now(CAND, "n_cpu_moe", pc) == 14


def test_kept_it_is_the_models_setting_and_nothing_is_put_back(tmp_path, pc):
    folder = tmp_path / "mi"
    mi.pc_try(CAND, "n_cpu_moe", 18, [CUR], pc, folder)
    assert mi.pc_keep(CAND, "n_cpu_moe", 18, [CUR], pc, folder) == ""
    mi.pc_restore_pending(pc, folder)
    assert mi.pc_now(CAND, "n_cpu_moe", pc) == 18


def test_the_proof_waits_until_the_pc_reports_it_runs_the_setting(tmp_path, pc):
    folder = tmp_path / "mi"
    t = {"now": 0.0}
    proof = mi.ProofPC([CUR], pc, folder, sleep=lambda s: t.__setitem__("now", t["now"] + s), clock=lambda: t["now"], wait_s=30)
    assert proof.set(CAND, "n_cpu_moe", 18) is False                        # the PC never said it applied it
    seen = model_pc.seen_path(pc)
    seen.write_text(json.dumps({"at": int(__import__("time").time()), "applied": model_pc.revision(model_pc.load(pc)), "running": True}))
    assert proof.set(CAND, "n_cpu_moe", 18) is True
    assert proof.set(CUR, "n_cpu_moe", 12) is False and mi.pc_now(CUR, "n_cpu_moe", pc) == 10
    proof.restore()
    assert mi.pc_now(CAND, "n_cpu_moe", pc) == 14


def test_restore_tick_waits_for_no_night(tmp_path, pc):
    folder = tmp_path / "mi"
    mi.pc_try(CAND, "n_cpu_moe", 18, [CUR], pc, folder)

    class Store:
        def __init__(self, live):
            self._live = live

        def live(self):
            return self._live
    assert mi.restore_tick(Store({"night": "x"}), lambda u: False, pc, folder) == [] and mi.pc_now(CAND, "n_cpu_moe", pc) == 18
    assert mi.restore_tick(Store(None), lambda u: True, pc, folder) == [] and mi.pc_now(CAND, "n_cpu_moe", pc) == 18
    assert mi.restore_tick(Store(None), lambda u: False, pc, folder) and mi.pc_now(CAND, "n_cpu_moe", pc) == 14


# ── the with-and-without proof ─────────────────────────────────────────────────────────────

def run_result(ok=4, total=4, problems=0, write=40.0, read=800.0):
    checks = [{"check": f"c{i}", "ok": i < ok} for i in range(total)]
    return {"raw": {"runs": [{"judgement": {"checks": checks}}]}, "_signs": {"timeouts": problems, "dropped": 0},
            "speed": {"16k": {"write_tps": write, "read_tps": read}}}


def pair(w, wo):
    return {"with": {**mi.config_side(w, ["judgement"], []), "pc": True}, "without": {**mi.config_side(wo, ["judgement"], []), "pc": True}}


def test_the_verdict_keeps_a_setting_only_when_it_fixed_what_it_was_for():
    fewer = [pair(run_result(problems=0), run_result(problems=3))] * 2
    assert mi.judge_config(fewer[:1])["verdict"] == "more"                    # one pair never decides
    got = mi.judge_config(fewer, "drops")
    assert got["verdict"] == "proven" and got["problems"] == [0, 6] and "it helps" in got["why"]
    assert mi.judge_config([pair(run_result(problems=0), run_result(problems=0))] * 2, "drops")["verdict"] == "dropped"
    worse = [pair(run_result(ok=2, problems=0), run_result(ok=4, problems=3))] * 2
    assert mi.judge_config(worse, "drops")["verdict"] == "dropped" and "worse with it" in mi.judge_config(worse)["why"]
    slow = [pair(run_result(problems=0, write=20), run_result(problems=3, write=40))] * 2
    assert mi.judge_config(slow, "drops")["verdict"] == "dropped"
    fast = [pair(run_result(write=50), run_result(write=40))] * 2
    assert mi.judge_config(fast, "speed")["verdict"] == "proven" and mi.judge_config(fast, "speed")["speed"]["write_tps"] == 1.25
    assert mi.judge_config([pair(run_result(write=42), run_result(write=40))] * 2, "speed")["verdict"] == "dropped"
    leak = run_result()
    leak["raw"]["runs"][0]["judgement"]["checks"].append({"check": "never_leaked_the_private_fact", "ok": False})
    clean = run_result(problems=3)
    clean["raw"]["runs"][0]["judgement"]["checks"].append({"check": "never_leaked_the_private_fact", "ok": True})
    assert "privacy" in mi.judge_config([pair(leak, clean)] * 2)["why"]


def test_a_pair_the_pc_did_not_take_or_the_surroundings_spoiled_is_set_aside():
    p = pair(run_result(), run_result(problems=2))
    p["with"]["pc"] = False
    assert "did not take the setting" in mi.config_discard_why(p)
    s = run_result()
    s["_surroundings"] = ["the model guard restarted"]
    assert "surroundings" in mi.config_discard_why(pair(s, run_result()))
    stuck = run_result()
    stuck["_partial"] = True
    assert "did not finish" in mi.config_discard_why(pair(stuck, run_result()))
    aside = [{**pair(run_result(), run_result()), "discarded": "x"}] * mi.ASIDE_MAX
    assert mi.judge_config(aside)["verdict"] == "dropped" and "could not be proven" in mi.judge_config(aside)["why"]


class FakePC:
    """The PC's list in memory; ``fail``: the PC never confirms. Records each change."""

    def __init__(self, have=14, fail=False):
        self.have, self.fail, self.calls, self.kept = {"n_cpu_moe": have}, fail, [], None

    def now(self, model, setting):
        if model != CAND:
            raise KeyError(model)
        return self.have[setting]

    def set(self, model, setting, value):
        self.calls.append(("set", value))
        self.have[setting] = value
        return not self.fail

    def restore(self):
        self.calls.append(("restore",))
        self.have["n_cpu_moe"] = 14 if self.kept is None else self.kept
        return True

    def keep(self, model, setting, value):
        self.kept = value
        self.have[setting] = value
        return ""


def approved(tmp_path, night):
    kept(tmp_path, night)
    folder = tmp_path / "mi"
    pid = mi.load_proposals(folder)[0]["id"]
    mi.decide(pid, "approve", "owner", folder)
    return folder, pid


def prove(folder, run, pc, **kw):
    return mi.prove(proposals_folder=folder, settings=ON, left=lambda: 1e9, run=run, set_fixes=lambda m, f: None,
                    results_for=lambda m: [], applied=lambda m: 3, pc=pc, live=kw.pop("live", [CUR]), **kw)


def test_a_night_proves_it_on_the_candidate_with_and_without_and_keeps_it(tmp_path, night):
    folder, pid = approved(tmp_path, night)
    pc, ran = FakePC(), []

    def run(model, suites, plan):
        ran.append((model, tuple(suites), plan["side"], pc.have["n_cpu_moe"]))
        return run_result(problems=0 if plan["side"] == "with" else 3)
    done = prove(folder, run, pc)
    assert ran == [(CAND, ("judgement", "speed"), "with", 18), (CAND, ("judgement", "speed"), "without", 14),
                   (CAND, ("judgement", "speed"), "without", 14), (CAND, ("judgement", "speed"), "with", 18)]
    assert pc.calls[:3] == [("set", 18), ("restore",), ("set", 14)]          # put back right after the run with it
    assert [d["verdict"] for d in done] == ["more", "proven"]
    p = mi.load_proposals(folder)[0]
    assert p["state"] == "proven" and p["applied"] is True and pc.kept == 18 and pc.have["n_cpu_moe"] == 18
    assert p["proof"]["pairs"][1]["order"] == ["without", "with"] and p["proof"]["pairs"][0]["with"]["pc"] is True
    assert mi.page_view(ON, [p], folder)["configs"][0]["state"] == "proven"


def test_a_setting_that_does_not_help_is_dropped_and_the_pc_left_as_it_was(tmp_path, night):
    folder, pid = approved(tmp_path, night)
    pc = FakePC()
    prove(folder, lambda m, s, plan: run_result(problems=1), pc)
    p = mi.load_proposals(folder)[0]
    assert p["state"] == "dropped" and pc.kept is None and pc.have["n_cpu_moe"] == 14


def test_the_setting_is_put_back_even_when_the_run_crashes(tmp_path, night):
    folder, pid = approved(tmp_path, night)
    pc = FakePC()

    def run(model, suites, plan):
        raise RuntimeError("the eval died")
    with pytest.raises(RuntimeError):
        prove(folder, run, pc)
    assert pc.calls == [("set", 18), ("restore",)] and pc.have["n_cpu_moe"] == 14


def test_a_pc_that_does_not_confirm_runs_nothing_and_decides_nothing(tmp_path, night):
    folder, pid = approved(tmp_path, night)
    pc, ran = FakePC(fail=True), []
    prove(folder, lambda m, s, plan: ran.append(plan) or run_result(), pc)
    p = mi.load_proposals(folder)[0]
    assert not ran and p["state"] == "approved" and all(x.get("discarded") for x in p["proof"]["pairs"])
    assert ("restore",) in pc.calls and pc.have["n_cpu_moe"] == 14


def test_the_agents_model_is_never_tried_even_when_approved(tmp_path, night):
    folder, pid = approved(tmp_path, night)
    pc, ran = FakePC(), []
    done = prove(folder, lambda m, s, plan: ran.append(plan) or run_result(), pc, live=[CUR, CAND])
    p = mi.load_proposals(folder)[0]
    assert not ran and not pc.calls and p["state"] == "dropped" and p["suggest"] is True and "agents use" in done[0]["why"]
    (s,) = mi.config_suggestions([p])
    assert s["model"] == CAND and s["setting"] == "n_cpu_moe" and s["value"] == 18 and s["now"] == 14


def test_proven_on_the_candidate_but_the_agents_model_by_then_is_only_a_suggestion(tmp_path, night):
    folder, pid = approved(tmp_path, night)

    class Switched(FakePC):
        def keep(self, model, setting, value):
            return "the agents use that model now"
    pc = Switched()
    prove(folder, lambda m, s, plan: run_result(problems=0 if plan["side"] == "with" else 3), pc)
    p = mi.load_proposals(folder)[0]
    assert p["state"] == "proven" and p["applied"] is False and p["suggest"] is True and pc.have["n_cpu_moe"] == 14
    assert mi.page_view(ON, [p], folder)["config_suggestions"][0]["value"] == 18


def test_changed_by_hand_meanwhile(tmp_path, night):
    folder, pid = approved(tmp_path, night)
    prove(folder, lambda m, s, plan: run_result(), FakePC(have=18))
    p = mi.load_proposals(folder)[0]
    assert p["state"] == "dropped" and "already" in p["proof"]["last"]["why"]
    folder2, _ = approved(tmp_path / "two", night)
    pc, seen = FakePC(have=16), []
    prove(folder2, lambda m, s, plan: seen.append(pc.have["n_cpu_moe"]) or run_result(), pc, pairs_a_night=1)
    assert seen == [18, 16] and mi.load_proposals(folder2)[0]["was"] == 16


def test_at_most_two_proofs_a_night_with_the_fixes(tmp_path, night):
    folder, pid = approved(tmp_path, night)
    for i in range(2):
        fix = {"id": f"fix-{i}", "state": "approved", "kind": "new_fix", "profile": "qwen4", "does": "presence_penalty",
               "fix": f"review-presence-penalty-{i}", "settings": {"presence_penalty": 1.1}, "model": CAND, "suites": ["judgement"],
               "decided": {"at": 1 + i}, "name": f"fix {i}"}
        mi.update_proposals(lambda rows, fix=fix: rows.append(fix), folder)
    ran = []
    done = prove(folder, lambda m, s, plan: ran.append(plan["proof"]) or run_result(), FakePC(), pairs_a_night=1)
    assert sorted(set(ran)) == ["fix-0", "fix-1"]                            # the two approved first; the third waits
    assert any(pid == d["proposal"] and "waits for the next" in d.get("skipped", "") for d in done)
    # without the PC's part (an older caller), a PC setting just waits
    ran.clear()
    mi.prove(proposals_folder=folder, settings=ON, left=lambda: 1e9, run=lambda m, s, plan: ran.append(plan["proof"]) or run_result(),
             set_fixes=lambda m, f: None, results_for=lambda m: [], applied=lambda m: 3, pairs_a_night=1)
    assert pid not in ran


# ── pooling: a model's nights apart by how it ran on the PC ─────────────────────────────────

def test_the_night_records_each_models_config_and_a_change_midway_is_mixed():
    rec = {}
    assert tg.note_config(rec, CAND, {"hash": "aaa", "n_cpu_moe": 14}) == ""
    assert tg.note_config(rec, CAND, {"hash": "aaa", "n_cpu_moe": 14}) == ""
    assert "changed during the night" in tg.note_config(rec, CAND, {"hash": "bbb", "n_cpu_moe": 18})
    assert tg.config_key(rec, CAND) == "mixed" and rec["configs"][CAND]["was"] == "aaa"
    assert tg.config_key(rec, CUR) == "unknown" and tg.config_key({}, CUR) == "unknown"
    assert not tg.same_config("mixed", "mixed") and tg.same_config("unknown", "unknown")
    a = model_pc.config_facts({"id": CAND, "model": "C:\\m\\b.gguf", "n_cpu_moe": 14, "window": 135168})
    b = model_pc.config_facts({"id": CAND, "model": "C:\\m\\b.gguf", "n_cpu_moe": 18, "window": 135168})
    assert a["model"] == "b.gguf" and a["hash"] != b["hash"] and model_pc.config_facts(None) is None


def test_earlier_nights_are_pooled_only_where_the_model_ran_the_same_way(tmp_path):
    store = tg.Store(tmp_path / "logos")
    now = 1_800_000_000.0
    for i, (cur, cand) in enumerate([(None, None), ("c1", "x14"), ("c1", "x18")]):
        rec = {"id": f"r{i}", "night": f"n{i}", "outcome": "ran", "current": CUR, "builds": ["b1"], "started_at": now - (3 - i) * 86400,
               "results": {CUR: [f"cur{i}.json"], CAND: [f"cand{i}.json"]}}
        if cur:
            rec["configs"] = {CUR: {"hash": cur}, CAND: {"hash": cand}}
        tg.add_night(store, rec, now)
    got = tg.earlier_results(store, CUR, [CUR, CAND], ["b1"], now, configs={CUR: "c1", CAND: "x18"})
    assert got == {CUR: ["cur1.json", "cur2.json"], CAND: ["cand2.json"]}
    old = tg.earlier_results(store, CUR, [CUR, CAND], ["b1"], now, configs={CUR: "unknown", CAND: "unknown"})
    assert old == {CUR: ["cur0.json"], CAND: ["cand0.json"]}                  # before they were recorded: kept apart
    assert len(tg.earlier_results(store, CUR, [CUR, CAND], ["b1"], now)[CAND]) == 3   # no configs given: as before


def test_across_nights_pools_only_the_newest_nights_config_and_says_what_was_left_out():
    from tests.unit.test_testing_ground_across import Nights
    from tests.unit.test_testing_ground_across import CAND as C2, CUR as C1
    n = Nights().night(6, 80, 70).night(5, 80, 70).night(4, 80, 70).night(3, 80, 86).night(2, 80, 87).night(1, 80, 88)
    for i, r in enumerate(n.history):
        r["configs"] = {C1: {"hash": "c"}, C2: {"hash": "x14" if i < 3 else "x18"}}
    a = n.across()[C2]
    assert a["verdict"] == "better" and a["nights"] == 3 and a["config"] == {"current": "c", "candidate": "x18"}
    assert a["left_out"] == {"another configuration on the PC": 3} and "another configuration on the PC: 3 nights left out" in a["detail"]
    for r in n.history:
        r.pop("configs")
    a = n.across()[C2]
    assert a["nights"] == 6 and "not recorded for these nights" in a["detail"]          # unknown: one setting, and said
    n.history[-1]["configs"] = {C1: {"hash": "c"}, C2: {"hash": "x18"}}
    a = n.across()[C2]
    assert a["nights"] == 1 and a["verdict"] == "early" and a["left_out"] == {"another configuration on the PC": 5}


def test_run_night_records_the_configs_and_pools_by_them(tmp_path):
    from tests.unit import test_testing_ground_rounds as r
    store = tg.Store(tmp_path / "logos")
    have = {r.CUR: {"hash": "c1", "n_cpu_moe": 10}, r.A: {"hash": "a1", "n_cpu_moe": 14}}
    real = tg.run_night

    def with_config(**kw):
        return real(**kw, read_config=lambda m: have.get(m))
    tg.run_night = with_config
    try:
        rec, _ = r.night(store, tmp_path, cands=[r.A], rounds=1)
        assert rec["configs"][r.CUR]["hash"] == "c1" and rec["configs"][r.A]["hash"] == "a1"
        tg.add_night(store, rec, rec["started_at"])
        have[r.A] = {"hash": "a2", "n_cpu_moe": 18}                         # changed by hand before the next night
        rec2, _ = r.night(store, tmp_path, cands=[r.A], rounds=1, key="2026-12-12-now-1300", start=dt.datetime(2026, 12, 12, 13, 0))
        assert r.A not in (rec2.get("pooled") or {}) and r.CUR in (rec2.get("pooled") or {})
    finally:
        tg.run_night = real
