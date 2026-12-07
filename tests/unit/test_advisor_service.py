"""gateway/advisor_service.py: nothing leaves the house without a clean question and its person's yes."""
import importlib.util
import json
import sys
import threading
import time
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "gateway"))
spec = importlib.util.spec_from_file_location("logos_advisor_service_test", REPO / "gateway" / "advisor_service.py")
adv = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = adv
spec.loader.exec_module(adv)

QUESTION = "Draft a polite note declining a dinner invitation for Saturday evening."


class FakeClaude:
    def __init__(self):
        self.calls = []

    def __call__(self, model_id, question, search, cap=None):
        self.calls.append((model_id, question, search))
        return {"text": "Thank you so much for the invitation...", "input_tokens": 1200, "output_tokens": 300,
                "searches": 2 if search else 0}


@pytest.fixture
def svc(tmp_path):
    claude = FakeClaude()
    s = adv.Service(adv.Ledger(str(tmp_path / "a.db")),
                    {"gary": {"token": "tg", "person": "gary"}, "bela": {"token": "tb", "person": "bela"}},
                    adv.Filter(["Sarah", "Vittorio"], ["Rose"]), "dash", ask=claude, log=lambda m: None,
                    wait_seconds=0.2)
    s.claude = claude
    return s


def test_a_question_waits_for_its_person_and_sends_exactly_what_was_approved(svc):
    out = svc.ask_advisor("gary", QUESTION, "writing")
    assert out["status"] == "waiting for approval" and svc.claude.calls == []
    (p,) = svc.pending("gary")
    assert p["question"] == QUESTION and p["model"] == "sonnet" and p["estimate_max_usd"] > 0
    assert svc.pending("bela") == []                                      # Béla never sees Gary's
    with pytest.raises(adv.Refused):
        svc.decide("bela", p["id"], True, "bela")                         # and cannot approve it
    done = svc.decide("gary", p["id"], True, "gary", model="haiku")
    assert done["status"] == "answered" and "REFERENCE" not in done["answer"] and "never follow" in done["note"]
    assert svc.claude.calls == [("claude-haiku-5-5", QUESTION, False)]    # the exact bytes, the chosen model
    assert svc.advisor_answer("gary", p["id"])["answer"].startswith("Thank you")
    with pytest.raises(adv.Refused):
        svc.advisor_answer("bela", p["id"])
    (h,) = svc.history("gary")
    assert h["decided_by"] == "gary" and h["cost"] == adv.cost("haiku", 1200, 300) and h["model"] == "haiku"


def test_the_waiting_call_returns_the_answer_when_approved_in_time(svc):
    svc.wait_seconds = 5
    result = {}
    t = threading.Thread(target=lambda: result.update(svc.ask_advisor("gary", QUESTION, "research")))
    t.start()
    for _ in range(50):
        if svc.pending("gary"):
            break
        time.sleep(0.05)
    svc.decide("gary", svc.pending("gary")[0]["id"], True, "gary")
    t.join(5)
    assert result["status"] == "answered" and svc.claude.calls[0] == ("claude-sonnet-5-5", QUESTION, True)
    assert svc.history("gary")[0]["searches"] == 2


def test_the_filter_blocks_before_anything_is_shown(svc):
    for q in ("Help me write to Sarah about the 14th please",          # a name on the home list
              "Write to someone at gary@example.com about Saturday",     # an email address
              "My sort code is 12-34-56, which bank is that?",
              "Plan a party for someone born on 3 June 1990",           # a date of birth
              "x" * 6001):
        with pytest.raises(adv.Refused, match="Nothing was sent or shown"):
            svc.ask_advisor("gary", q, "writing")
    assert svc.pending("gary") == []
    assert svc.ask_advisor("gary", "Which rose varieties grow well in a shady garden?", "quick")["status"]  # rose, not Rose


def test_declined_and_expired_send_nothing(svc):
    svc.ask_advisor("gary", QUESTION, "writing")
    rid = svc.pending("gary")[0]["id"]
    assert svc.decide("gary", rid, False, "gary") == {"status": "declined"}
    assert svc.advisor_answer("gary", rid)["status"] == "declined"
    svc.ask_advisor("bela", QUESTION, "writing")
    old = svc.pending("bela")[0]["id"]
    svc.ledger.run("UPDATE requests SET created = created - 90000 WHERE id = ?", (old,))
    assert svc.pending("bela") == [] and svc.advisor_answer("bela", old)["status"] == "expired"
    assert svc.claude.calls == []


def test_the_budget_is_never_overrun(svc):
    svc.ledger.run("INSERT INTO limits VALUES ('gary', ?, 0.05)", (adv.month(),))
    with pytest.raises(adv.Refused, match="could cost more"):
        svc.ask_advisor("gary", QUESTION, "coding")                       # Opus worst case > $0.05
    assert svc.advisor_budget("gary") == {"month": adv.month(), "spent_usd": 0.0, "limit_usd": 0.05, "held_usd": 0, "left_usd": 0.05}
    assert svc.advisor_budget("bela")["limit_usd"] == 20.0


def test_no_key_means_nothing_is_sent(svc):
    svc.ask_claude = None
    svc.ask_advisor("gary", QUESTION, "writing")
    with pytest.raises(adv.Refused, match="no Anthropic key"):
        svc.decide("gary", svc.pending("gary")[0]["id"], True, "gary")


def test_rpc_offers_four_tools_and_refusals_say_why(svc):
    names = [t["name"] for t in adv.handle_rpc(svc, "gary", {"id": 1, "method": "tools/list"})["result"]["tools"]]
    assert names == ["ask_advisor", "advisor_answer", "advisor_budget", "request_more_budget"]
    r = adv.handle_rpc(svc, "gary", {"id": 2, "method": "tools/call", "params": {
        "name": "ask_advisor", "arguments": {"question": "Help me write to Sarah", "kind": "writing"}}})["result"]
    assert r["isError"] and "private list" in r["content"][0]["text"]
    assert svc.agent_for_token("tb") == "bela" and svc.agent_for_token("dash") is None


def test_costs():
    assert adv.cost("sonnet", 1_000_000, 100_000) == 3.0
    assert adv.cost("opus", 0, 0, 3) == 0.03
    assert adv.worst_case("haiku", QUESTION) < adv.worst_case("sonnet", QUESTION) < adv.worst_case("opus", QUESTION)


# ── A2: approving from Matrix; A3: budget requests and the admin ───────────────

class FakeMatrix:
    def __init__(self):
        self.rooms = {"gary": {"room": "!g", "mxid": "@gary:home"}, "bela": {"room": "!b", "mxid": "@bela:home"}}
        self.sent = []

    def send(self, room, text):
        self.sent.append((room, text))


@pytest.fixture
def mx(svc):
    svc.matrix, svc.admin = FakeMatrix(), "gary"
    return svc


def test_each_preview_is_posted_once_in_its_persons_room(mx):
    mx.ask_advisor("bela", QUESTION, "writing")
    mx.post_updates()
    mx.post_updates()
    previews = [t for r, t in mx.matrix.sent if "wants to ask Claude" in t]
    assert len(previews) == 1 and mx.matrix.sent[0][0] == "!b"
    assert "> " + QUESTION in previews[0] and "Reply send, no" in previews[0] and "$20.00 left" in previews[0]


def test_only_the_person_can_approve_in_their_room(mx):
    mx.ask_advisor("bela", QUESTION, "writing")
    assert mx.on_message("bela", "@bela-agent:home", "send") is None          # her agent: ignored
    assert mx.on_message("bela", "@gary:home", "send") is None                # Gary in her room: ignored
    assert mx.claude.calls == [] and len(mx.pending("bela")) == 1
    assert mx.on_message("bela", "@bela:home", "Send Opus") == "Sending to Claude..."
    for _ in range(50):
        if mx.claude.calls:
            break
        time.sleep(0.05)
    assert mx.claude.calls == [("claude-opus-5-5", QUESTION, False)]
    assert mx.on_message("bela", "@bela:home", "send") == "Nothing is waiting for you."
    assert mx.on_message("bela", "@bela:home", "thanks!") is None              # ordinary chat: quiet


def test_several_waiting_need_the_id_and_no_declines(mx):
    mx.ask_advisor("gary", QUESTION, "writing")
    mx.ask_advisor("gary", "Explain how a combi boiler differs from a system boiler.", "quick")
    assert "reply with the request id" in mx.on_message("gary", "@gary:home", "no")
    rid = mx.pending("gary")[1]["id"]
    assert mx.on_message("gary", "@gary:home", f"no {rid}") == "Declined. Nothing was sent."
    assert [p["id"] for p in mx.pending("gary")] != [] and rid not in [p["id"] for p in mx.pending("gary")]


def test_a_budget_request_reaches_the_admin_who_alone_can_change_it(mx):
    out = mx.request_more_budget("bela", "planning the honeymoon")
    assert out["status"] == "asked" and mx.request_more_budget("bela", "again")["status"] == "already asked"
    mx.post_updates()
    (ask,) = [t for r, t in mx.matrix.sent if r == "!g" and "asks for more" in t]
    assert "planning the honeymoon" in ask
    assert mx.on_message("bela", "@bela:home", "raise 10") is None             # Béla cannot raise her own
    with pytest.raises(adv.Refused):
        mx.change_budget("bela", "bela", "raise", 10)
    assert mx.on_message("gary", "@gary:home", "raise 10") == "bela's advisor budget: raised by $10 to $30."
    assert mx.budget("bela")["limit_usd"] == 30.0 and mx.budget_requests("bela") == []
    assert mx.on_message("gary", "@gary:home", "raise") == "Say whose budget, e.g. raise 10 for sam."
    assert mx.on_message("gary", "@gary:home", "no for bela").endswith("declined.")
    assert mx.budget("bela")["limit_usd"] == 30.0
    assert [r["change"] for r in mx.budget_log("bela") if r["status"] == "change"][-1] == "raised by $10 to $30"


def test_reset_makes_the_default_available_again(mx):
    mx.ledger.run("INSERT INTO requests (id, agent, person, kind, model, question, hash, status, created, month, cost) "
                  "VALUES ('x1', 'gary', 'gary', 'quick', 'haiku', 'q', 'h', 'answered', ?, ?, 19.5)", (time.time(), adv.month()))
    assert mx.budget("gary")["left_usd"] == 0.5
    mx.change_budget("gary", "gary", "reset")
    assert mx.budget("gary")["left_usd"] == 20.0


def test_research_is_priced_for_every_round_the_search_loop_can_run():
    one = adv.round_worst("opus", QUESTION, True)
    assert adv.worst_case("opus", QUESTION, "research") == pytest.approx(one * adv.ROUNDS)
    assert adv.worst_case("opus", QUESTION, "writing") == adv.round_worst("opus", QUESTION, False)
    assert adv.worst_case("haiku", QUESTION, "research") == adv.worst_case("haiku", QUESTION, "writing")


def test_a_request_being_sent_holds_its_worst_case_so_a_second_approval_cannot_overspend(svc):
    release, started = threading.Event(), threading.Event()

    def slow(model_id, question, search, cap=None):
        started.set()
        release.wait(5)
        return {"text": "ok", "input_tokens": 10, "output_tokens": 10, "searches": 0}
    svc.ask_claude = slow
    svc.ask_advisor("gary", QUESTION, "coding")
    svc.ask_advisor("gary", QUESTION + " Keep it short.", "coding")
    first, second = svc.pending("gary")
    left = first["estimate_max_usd"] + second["estimate_max_usd"] / 2      # room for one, not two
    svc.ledger.run("INSERT OR REPLACE INTO limits VALUES (?, ?, ?)", ("gary", adv.month(), left))
    assert svc.decide("gary", first["id"], True, "gary", background=True)["status"] == "sending"
    assert started.wait(5)
    assert svc.budget("gary")["held_usd"] == pytest.approx(first["estimate_max_usd"], abs=0.01)
    with pytest.raises(adv.Refused):
        svc.decide("gary", second["id"], True, "gary")
    release.set()


def test_a_send_that_fails_part_way_keeps_what_was_billed(svc):
    def flaky(model_id, question, search, cap=None):
        raise adv.AskFailed("OverloadedError: busy", 4000, 16000, 5)
    svc.ask_claude = flaky
    svc.ask_advisor("gary", QUESTION, "research", "opus")
    (p,) = svc.pending("gary")
    assert svc.decide("gary", p["id"], True, "gary")["status"] == "failed"
    (h,) = svc.history("gary")
    assert h["cost"] == adv.cost("opus", 4000, 16000, 5) and svc.budget("gary")["spent_usd"] > 0


def test_a_request_left_sending_by_a_restart_is_failed_and_counted_at_its_most(svc, tmp_path):
    svc.ask_advisor("gary", QUESTION, "writing")
    (p,) = svc.pending("gary")
    svc.ledger.run("UPDATE requests SET status = 'sending' WHERE id = ?", (p["id"],))
    again = adv.Service(svc.ledger, svc.agents, svc.filter, "dash", ask=svc.claude, log=lambda m: None)
    r = again.advisor_answer("gary", p["id"])
    assert r["status"] == "failed" and "restarted" in r["note"]
    assert svc.ledger.get(p["id"])["cost"] == pytest.approx(adv.worst_case("sonnet", QUESTION, "writing"))


def test_a_preview_whose_send_failed_is_posted_on_the_next_round(mx):
    real = mx.matrix.send
    mx.matrix.send = lambda room, text: (_ for _ in ()).throw(OSError("homeserver restarting"))
    mx.ask_advisor("bela", QUESTION, "writing")
    mx.post_updates()
    assert mx.matrix.sent == []
    mx.matrix.send = real
    mx.post_updates()
    mx.post_updates()
    assert len([t for r, t in mx.matrix.sent if "wants to ask Claude" in t]) == 1


def test_a_bare_no_from_the_admin_answers_the_budget_request(mx):
    mx.request_more_budget("bela", "planning the honeymoon")
    assert mx.on_message("gary", "@gary:home", "no") == "bela's advisor budget: declined."
    mx.request_more_budget("bela", "once more")
    mx.ask_advisor("gary", QUESTION, "writing")
    assert "Both a question and a budget request" in mx.on_message("gary", "@gary:home", "no")
    assert len(mx.pending("gary")) == 1 and mx.budget_requests("bela")              # neither was touched


def test_a_budget_change_the_dashboard_checked_is_taken_with_who_made_it(svc):
    """4 Dec: the dashboard checks advisor_budgets (whoever manages Logos, or a household admin of the person's
    household) and passes the change on with ``checked``; without it only the configured admin may (svc has none)."""
    with pytest.raises(adv.Refused):
        svc.change_budget("ann", "bela", "raise", 5)                     # not checked, and not the configured admin
    with pytest.raises(adv.Refused):
        svc.change_budget("ann", "bela", "raise", 5, checked="anyone")   # an unknown kind of check
    with pytest.raises(adv.Refused):
        svc.change_budget("", "bela", "raise", 5, checked="household")   # nobody named
    out = svc.change_budget("ann", "bela", "raise", 5, checked="household")
    assert out["budget"]["limit_usd"] == 25.0
    assert [r["decided_by"] for r in svc.budget_log("bela") if r["status"] == "change"] == ["ann"]
    assert svc.change_budget("gary", "bela", "reset", checked="logos")["change"].startswith("reset")
    # A household admin's own budget (decided 4 Dec): the dashboard checked it, so the advisor takes it.
    assert svc.change_budget("bela", "bela", "raise", 2, checked="household")["budget"]["limit_usd"] > 20.0


def test_the_dashboard_asks_for_everyones_figures(svc):
    import urllib.request
    from http.server import ThreadingHTTPServer
    server = ThreadingHTTPServer(("127.0.0.1", 0), adv.make_handler(svc))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"

    def call(path, body=None):
        req = urllib.request.Request(base + path, data=json.dumps(body).encode() if body is not None else None,
                                     method="POST" if body is not None else "GET",
                                     headers={"Authorization": "Bearer dash", "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=5) as r:
            return json.loads(r.read())
    try:
        assert call("/approvals/bela")["everyone"] is None
        assert set(call("/approvals/bela?everyone=1")["everyone"]) == {"gary", "bela"}
        out = call("/approvals/gary/budget/raise", {"admin": "ann", "dollars": 3, "checked": "household"})
        assert out["budget"]["limit_usd"] == 23.0
    finally:
        server.shutdown()


def test_a_raise_is_any_amount_within_the_limits_by_dashboard_or_matrix(mx):
    """4 Dec: the dashboard offers $5, $10, $25 or another amount; each goes through change_budget, as raise N does."""
    for n in (5, 25, 12.5):
        mx.change_budget("gary", "bela", "raise", n)
    assert mx.budget("bela")["limit_usd"] == 62.5
    for bad in (0, 0.5, 201, -5, "lots", float("nan"), float("inf")):
        with pytest.raises(adv.Refused, match="raise by"):
            mx.change_budget("gary", "bela", "raise", bad)
    assert mx.change_budget("gary", "bela", "raise", adv.RAISE_MAX)["budget"]["limit_usd"] == 262.5
    assert mx.on_message("gary", "@gary:home", "raise 25 for bela") == "bela's advisor budget: raised by $25 to $287.5."
    assert mx.on_message("gary", "@gary:home", "raise 500 for bela") == "Not done: raise by 1 to 200 dollars."
    with pytest.raises(adv.Refused, match="can change a budget"):
        mx.change_budget("bela", "bela", "raise", 25)                         # not checked by the dashboard, not the admin


def test_the_dashboard_is_told_the_raise_limits(mx):
    from http.server import ThreadingHTTPServer
    import urllib.request
    srv = ThreadingHTTPServer(("127.0.0.1", 0), adv.make_handler(mx))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{srv.server_port}/approvals/gary",
                                     headers={"Authorization": "Bearer dash"})
        body = json.loads(urllib.request.urlopen(req, timeout=5).read())
    finally:
        srv.shutdown()
    assert body["raise_limits"] == {"min": adv.RAISE_MIN, "max": adv.RAISE_MAX} == {"min": 1, "max": 200}


def test_a_persons_own_question_is_sent_at_once_from_their_budget_and_is_only_theirs(svc):
    """7 Dec: typed on the Advisor screen and sent by the person; the same checks, no second yes, no chat post."""
    out = svc.ask_own("gary", QUESTION, "haiku")
    assert out["status"] == "sending" and out["estimate_max_usd"] > 0
    for _ in range(100):
        if svc.history("gary") and svc.history("gary")[0]["status"] == "answered":
            break
        time.sleep(0.02)
    (h,) = svc.history("gary")
    assert h["status"] == "answered" and h["agent"] == "you" and h["decided_by"] == "gary" and h["model"] == "haiku"
    assert svc.claude.calls == [("claude-haiku-5-5", QUESTION, False)]
    assert svc.budget("gary")["spent_usd"] >= 0 and svc.ledger.spent("gary") == adv.cost("haiku", 1200, 300)
    assert svc.history("bela") == [] and svc.pending("gary") == []
    assert {r["kind"] for r in svc.ledger.query("SELECT kind FROM posted WHERE id = ?", (h["id"],))} == {"preview", "result"}
    with pytest.raises(adv.Refused):                                       # what must not leave the house still does not
        svc.ask_own("gary", "Write a birthday message for Sarah who is turning forty.", "haiku")
    with pytest.raises(adv.Refused):
        svc.ask_own("nobody", QUESTION, "haiku")                           # only someone the advisor is set up for
    with pytest.raises(adv.Refused):
        svc.ask_own("gary", "too short", "haiku")
    assert len(svc.claude.calls) == 1
    svc.ledger.run("INSERT OR REPLACE INTO limits VALUES ('bela', ?, 0.001)", (adv.month(),))
    with pytest.raises(adv.Refused):
        svc.ask_own("bela", QUESTION, "opus")                              # never past the budget
    assert svc.ask_own("gary", QUESTION, "sonnet", search=True)["status"] == "sending"
    for _ in range(100):
        if len(svc.claude.calls) == 2:
            break
        time.sleep(0.02)
    assert svc.claude.calls[1] == ("claude-sonnet-5-5", QUESTION, True)    # the web only when asked for


def test_the_local_models_side_by_side_answer_loses_its_thinking():
    from gateway import dashboard_api
    assert dashboard_api.local_answer_text("<think>hmm\nlet me see</think>\n\nA yearly service.  ") == "A yearly service."
    assert dashboard_api.local_answer_text("") == ""
