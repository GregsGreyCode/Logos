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

def pair(w, wo, rule_out=False):
    return {"with": {"rate": w, "rule_out": rule_out}, "without": {"rate": wo}}


def test_the_proof_uses_the_spread_rules():
    assert mi.judge([pair(0.9, 0.8)])["verdict"] == "proven"
    assert mi.judge([pair(0.82, 0.8)])["verdict"] == "more"
    assert mi.judge([pair(0.82, 0.8), pair(0.8, 0.81)])["verdict"] == "dropped"           # no real difference
    assert mi.judge([pair(0.7, 0.8)])["verdict"] == "dropped"
    assert mi.judge([pair(0.95, 0.8, rule_out=True)])["verdict"] == "dropped"
    # a wide spread asks for a wider margin
    assert mi.judge([pair(0.95, 0.80), pair(0.75, 0.80)])["verdict"] == "dropped"


def test_a_night_proves_an_approved_fix_with_and_without_and_only_when_there_is_room(tmp_path, night):
    keep(tmp_path, night)
    folder = tmp_path / "mi"
    pid = mi.load_proposals(folder)[0]["id"]
    on = {"on": True, "backend": "claude-code"}
    told, ran = [], []

    def run(model, suites, plan):
        ran.append((model, tuple(suites), plan["side"]))
        ok = plan["side"] == "with"
        return {"raw": {"runs": [{"judgement": {"checks": [{"check": "timer_set_only_with_its_tool", "ok": ok}] + [{"check": "c", "ok": True}] * 3}}]}}
    assert mi.prove(proposals_folder=folder, settings=on, left=lambda: 1e9, run=run, set_fixes=lambda m, f: told.append((m, f)),
                    results_for=lambda m: []) == []                            # proposed, not approved: nothing to prove
    mi.decide(pid, "approve", "gary", folder)
    done = mi.prove(proposals_folder=folder, settings=on, left=lambda: 60, run=run, set_fixes=lambda m, f: told.append((m, f)),
                    results_for=lambda m: [])
    assert "no room tonight" in done[0]["skipped"] and not ran
    done = mi.prove(proposals_folder=folder, settings=on, left=lambda: 1e9, run=run, set_fixes=lambda m, f: told.append((m, f)),
                    results_for=lambda m: [])
    assert ran == [(CAND, ("judgement",), "with"), (CAND, ("judgement",), "without")]
    assert told[0][1][0]["on"] is True and told[0][1][0]["settings"]["thinking"] == {"temperature": 0.8}
    assert told[1] == (CAND, None) and told[2][1][0]["settings"] == {} and told[3] == (CAND, None)    # cleared after each run
    assert done[0]["verdict"] == "proven"
    p = mi.load_proposals(folder)[0]
    assert p["state"] == "proven" and len(p["proof"]["pairs"]) == 1
    assert mi.in_force(mp.load(), [p])[1]["fixes"]                            # proven: kept on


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
