"""Draft events and emails are two lists; an agent claims an action only from a tool's own words (18 Dec: "These
need no reply" about draft events was answered "Marking those as done - they're out of your inbox now", with no tool
call)."""
import pathlib
import sys

import pytest

from gateway import calendar_service as cs
from gateway import mail_service as ms

REPO = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from test_calendar_service import dsvc  # noqa: E402,F401
from test_mail_service import svc, G, row  # noqa: E402,F401


def words(p):
    return " ".join((REPO / p).read_text().split())


def test_the_souls_keep_the_two_lists_apart_and_claim_only_what_a_tool_said():
    mail, cal, judge = words("souls/_shared/mail.md"), words("souls/_shared/calendar.md"), words("souls/_shared/judgement.md")
    assert "Emails and draft events are two lists" in mail
    assert 'never "in your inbox", never "an email that needs a reply" and never a "pending item"' in mail
    assert "call `discard_draft` with their `ids`, not `mail_no_reply`" in mail
    assert "if it is unclear which list they mean, ask in one line" in mail
    assert "If you did not call a tool in this answer, nothing was done" in mail
    assert "`discard_draft` with `ids`" in cal and "in your inbox" not in cal
    assert "unless the tool call for it returned and said so" in judge and "when it gives one" in judge
    assert 'No tool takes an email out of the Inbox: never "out of your inbox"' in judge and "which page, which button" in judge


def test_mail_tools_say_exactly_what_changed(svc):
    svc.mail_for_calendar("gary")                                  # the first call switches it on
    o = svc.mail_calendar_done("gary", ["nonsense"])
    assert o["done"] == 0 and "say" not in o                     # a note to the model, never words for the person
    assert "read for dates" in o["note"] and "Nothing your person sees changed" in o["note"]
    assert "Never tell them these emails were marked or handled" in o["note"]
    tools = {t["name"]: t["description"] for t in ms.TOOLS}
    assert "never say anything was marked or done" in tools["mail_calendar_done"]
    assert "not for draft calendar events (discard_draft)" in tools["mail_no_reply"]
    assert "Draft calendar events are not emails" in tools["mail_needs_reply"]
    assert "never tell them these emails were marked or handled" in svc.mail_for_calendar("gary")["note"].lower()
    assert "say" not in svc.mail_for_calendar("gary")


def test_no_reply_says_it_in_fixed_words(svc):
    svc.store.put([{**row("o:70", thread="t70", frm="sam@example.org", subject="Numbers?",
                          body="Could you confirm the numbers? Can you let us know?", to="gary@hotmail.example", hours=2),
                    "person": "gary", "box": G}])
    out = svc.mail_no_reply("gary", f"{G}:o:70")
    assert out["say"] == "Set aside: off the needs-a-reply list. Nothing in the mailbox changed."
    assert svc.mail_no_reply("gary", f"{G}:o:70", undo=True)["say"] == "No longer set aside. Nothing in the mailbox changed."


def _drafts(d, who="gary", n=3):
    return [d.propose_event(who, "personal", f"Thing {i}", f"2026-12-0{i + 2} 09:00", source="email from Example Goods",
                            sender=f"a{i}@x.example", sure=False)["draft"]["id"] for i in range(n)]


def test_discard_several_drafts_at_once(dsvc):
    ids = _drafts(dsvc)
    out = dsvc.discard_draft("gary", ids=ids[:2] + ["nope"])
    assert out["discarded"] == ids[:2] and out["count"] == 2 and out["not_found"] == ["nope"]
    assert out["say"].startswith("Discarded 2 draft events: “Thing 0”; “Thing 1”.") and "no email changed" in out["say"]
    assert "1 not found." in out["say"] and "list_drafts" in out["note"] and "list_drafts" not in out["say"]
    assert [d["id"] for d in dsvc.list_drafts("gary")["drafts"]] == [ids[2]]


def test_discarding_again_is_not_an_error_and_counts_nothing(dsvc):
    ids = _drafts(dsvc, n=2)
    dsvc.discard_draft("gary", ids=ids)
    out = dsvc.discard_draft("gary", ids=ids)
    assert out["count"] == 0 and out["discarded"] == [] and len(out["already_dealt_with"]) == 2
    assert out["say"].startswith("Discarded 0 draft events.") and "2 had been dealt with already" in out["say"]


def test_discard_one_keeps_its_old_answer_and_refusal(dsvc):
    ids = _drafts(dsvc, n=1)
    out = dsvc.discard_draft("gary", ids[0])
    assert out["discarded"] == ids[0] and out["say"].startswith("Discarded 1 draft event: “Thing 0”.")
    with pytest.raises(Exception, match="discarded already"):
        dsvc.discard_draft("gary", ids[0])


def test_only_the_persons_own_drafts(dsvc):
    mine = _drafts(dsvc, n=1)
    dsvc.agents["bela"] = {**dsvc.agents["gary"], "token": "tb", "person": "bela"}
    other = _drafts(dsvc, who="bela", n=1)
    out = dsvc.discard_draft("gary", ids=mine + other)
    assert out["discarded"] == mine and out["not_found"] == other
    assert [d["id"] for d in dsvc.list_drafts("bela")["drafts"]] == other


def test_accept_and_undo_say_what_they_did(dsvc):
    a, = _drafts(dsvc, n=1)
    assert dsvc.accept_draft("gary", a)["say"] == "Added to the calendar: “Thing 0”. It is no longer a draft."
    assert dsvc.undo_draft("gary", a)["say"] == "Taken out of the calendar again: “Thing 0”."


def test_discard_is_audited_and_described_for_several(dsvc):
    ids = _drafts(dsvc, n=2)
    logged = []
    dsvc.log = logged.append
    dsvc.discard_draft("gary", ids=ids)
    assert logged == [f"gary discard_draft {ids[0]} {ids[1]} (of 2)"]
    tool = next(t for t in cs.TOOLS if t["name"] == "discard_draft")
    assert "ids" in tool["inputSchema"]["properties"] and "mail_no_reply" in tool["description"]


def test_a_dedupe_and_odd_ids(dsvc):
    ids = _drafts(dsvc, n=3)
    out = dsvc.discard_draft("gary", ids=[ids[0], ids[0], 7, None, "", f" {ids[1]} "])
    assert out["discarded"] == [ids[0], ids[1]] and out["not_found"] == ["7", ""]
    assert dsvc.discard_draft("gary", ids=ids[2])["discarded"] == [ids[2]]            # a bare string is one id


def _fixed_ids(monkeypatch, wanted):
    """Draft ids made from these hex strings, in order, so a test does not hang on random ids."""
    import types
    real, left = cs.uuid.uuid4, list(wanted)
    monkeypatch.setattr(cs.uuid, "uuid4", lambda: types.SimpleNamespace(hex=left.pop(0)) if left else real())


def test_ids_that_look_like_numbers_stay_ids(dsvc, monkeypatch):
    odd = ["2580e86890", "1e99999999", "1234567890"]               # a float, an overflow to inf, an int, as JSON
    _fixed_ids(monkeypatch, [i + "ffffffffffffffffffffff" for i in odd])
    ids = _drafts(dsvc, n=3)
    assert ids == odd
    assert dsvc.discard_draft("gary", ids=ids[0])["discarded"] == [ids[0]]            # a bare string is one id
    assert dsvc.discard_draft("gary", ids=f" {ids[1]} ")["discarded"] == [ids[1]]
    assert dsvc.discard_draft("gary", ids=f'"{ids[2]}"')["discarded"] == [ids[2]]     # one JSON string
    assert cs.id_list("2580e86890") == ["2580e86890"] and cs.id_list('["1e5", 7]') == ["1e5", "7"]


def test_the_plugin_reads_number_like_ids_as_ids():
    import importlib.util
    spec = importlib.util.spec_from_file_location("wc_ids_n", REPO / "infra/agent-plugins/logos-web-confirm/__init__.py")
    wc = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(wc)
    for value in ("2580e86890", " 1e99999999 ", '"2580e86890"', '["2580e86890"]', ["2580e86890"], None, 7):
        assert wc._id_list(value) == cs.id_list(value), value
    assert wc._id_list("2580e86890") == ["2580e86890"]


def test_ids_as_a_json_list_in_a_string(dsvc):
    import json
    ids = _drafts(dsvc, n=2)
    out = dsvc.discard_draft("gary", ids=json.dumps(ids))
    assert out["discarded"] == ids


def test_id_and_ids_together_and_neither_are_refused(dsvc):
    ids = _drafts(dsvc, n=2)
    with pytest.raises(Exception, match="either id .* or ids"):
        dsvc.discard_draft("gary", ids[0], ids=[ids[1]])
    with pytest.raises(Exception, match="Give id .* or ids"):
        dsvc.discard_draft("gary")
    assert len(dsvc.list_drafts("gary")["drafts"]) == 2                               # nothing was touched


def test_at_most_fifty_ids(dsvc):
    ids = _drafts(dsvc, n=1)
    with pytest.raises(Exception, match="At most 50"):
        dsvc.discard_draft("gary", ids=[f"x{i}" for i in range(51)])
    assert dsvc.discard_draft("gary", ids=[f"x{i}" for i in range(50)])["count"] == 0
    assert len(dsvc.list_drafts("gary")["drafts"]) == 1


def test_titles_in_a_say_are_cleaned_cut_and_counted():
    assert cs.say_title("  Dinner \n at   Example Goods ") == "“Dinner at Example Goods”"
    assert cs.say_title("x" * 200) == "“" + "x" * 79 + "…”"
    named = cs.say_titles([f"T{i}" for i in range(11)])
    assert named.count("“") == 8 and named.endswith("; and 3 more") and "T8" not in named


def test_the_batch_says_at_most_eight_titles(dsvc):
    ids = [dsvc.propose_event("gary", "personal", f"Thing {i}", f"2026-12-{i + 2:02d} 09:00", source="email", sender=f"a{i}@x.example",
                              sure=False)["draft"]["id"] for i in range(10)]
    out = dsvc.discard_draft("gary", ids=ids)
    assert out["count"] == 10 and "and 2 more" in out["say"] and out["say"].count("“") == 8


def test_a_press_on_add_that_came_first_wins_the_race(dsvc, monkeypatch):
    a, b = _drafts(dsvc, n=2)
    real, done = dsvc.drafts.run, []
    def add_b_first(sql, args=()):                       # the person presses Add on b between the read and the write
        if sql.startswith("SELECT * FROM drafts WHERE id = ? AND person = ?") and args[0] == b and not done:
            done.append(1)
            rows = real(sql, args)
            dsvc.accept_draft("edit:gary", b)
            return rows
        return real(sql, args)
    monkeypatch.setattr(dsvc.drafts, "run", add_b_first)
    out = dsvc.discard_draft("gary", ids=[a, b])
    assert out["discarded"] == [a] and out["already_dealt_with"] == [{"id": b, "status": "added"}]
    assert "1 had been dealt with already" in out["say"]


def test_a_failure_midway_reports_what_was_done_and_is_audited(dsvc, monkeypatch):
    a, b = _drafts(dsvc, n=2)
    logged = []
    dsvc.log = logged.append
    real = dsvc._discard_one
    def boom(agent, person, r):
        if r["id"] == b:
            raise RuntimeError("disk full")
        return real(agent, person, r)
    monkeypatch.setattr(dsvc, "_discard_one", boom)
    out = dsvc.discard_draft("gary", ids=[a, b])
    assert out["discarded"] == [a] and out["error"] is True and "stopped on an error" in out["say"]
    assert "disk full" not in str(out)                                       # exception text stays out of the model's answer
    assert logged and "disk full" in logged[0] and a in logged[0]


def test_ids_through_the_tool_call(dsvc):
    ids = _drafts(dsvc, n=2)
    got = cs.handle_rpc(dsvc, "gary", {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                       "params": {"name": "discard_draft", "arguments": {"ids": ids}}})
    text = got["result"]["content"][0]["text"]
    assert not got["result"].get("isError") and "Discarded 2 draft events" in text
    both = cs.handle_rpc(dsvc, "gary", {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                                        "params": {"name": "discard_draft", "arguments": {"id": ids[0], "ids": ids}}})
    assert both["result"]["isError"]


def test_an_accepted_change_says_changed(dsvc):
    ev = dsvc.add_event("gary", "personal", "Parcel", "2026-12-03 12:00", "2026-12-03 16:00")["added"]
    change = dsvc.propose_event("gary", "personal", "Parcel", "2026-12-03 08:00", "2026-12-03 09:00",
                                sender="shipment@shop.example")["draft"]
    out = dsvc.accept_draft("edit:gary", change["id"])
    assert out["say"] == "Changed in the calendar: “Parcel”."
    assert out["note"] == "“Parcel” is changed to the new time."
    assert [e["start"] for e in dsvc.list_events("gary", "2026-12-03")["events"]] == ["2026-12-03 08:00"] and ev["id"]


def test_a_refused_undo_does_not_say_it_was_taken_out(dsvc, monkeypatch):
    a, = _drafts(dsvc, n=1)
    dsvc.accept_draft("gary", a)
    refused = sys.modules[type(dsvc).__module__].Refused      # the loader gives the service its own class
    def gone(agent, event_id):
        raise refused("gone")
    monkeypatch.setattr(dsvc, "cancel_event", gone)
    out = dsvc.undo_draft("gary", a)
    assert "nothing was taken out" in out["say"] and "Taken out" not in out["say"]


def test_a_calendar_off_mail_calendar_done_has_no_say(svc, monkeypatch):
    monkeypatch.setattr(svc, "calendar_off", lambda agent: True)
    out = svc.mail_calendar_done("gary", ["x"])
    assert out["done"] == 0 and "say" not in out and out["note"] == ms.CALENDAR_OFF


def test_a_draft_counts_even_if_what_follows_its_update_fails(dsvc, monkeypatch):
    a, b = _drafts(dsvc, n=2)
    def boom(agent, person, r):
        raise RuntimeError("after")
    monkeypatch.setattr(dsvc, "_after_discard", boom)
    out = dsvc.discard_draft("gary", ids=[a, b])
    assert out["discarded"] == [a] and out["count"] == 1 and "titles" not in out
    assert [d["id"] for d in dsvc.list_drafts("gary")["drafts"]] == [b]


def test_a_title_cannot_close_the_quote_or_carry_a_link():
    t = cs.say_title('Dinner" [click](http://x.example) <b>`rm`</b> “done”; later')
    assert t.startswith("“") and t.endswith("”") and t.count("“") == 1 and t.count("”") == 1
    assert not any(c in t[1:-1] for c in '"[]()<>`“”;')
    assert "Dinner" in t and ", later" in t


def test_the_plugin_and_the_service_agree_on_odd_ids(dsvc):
    import importlib.util
    spec = importlib.util.spec_from_file_location("wc_ids", REPO / "infra/agent-plugins/logos-web-confirm/__init__.py")
    wc = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(wc)
    ids = _drafts(dsvc, n=2)
    for odd, expected in (([ids[0], f" {ids[0]} ", None, "", 7], [ids[0], "", "7"]),
                          (f'["{ids[1]}", " {ids[1]} "]', [ids[1]]),
                          ('"just one"', ["just one"]), ("not json", ["not json"])):
        what, target = wc.describe("mcp__calendar__discard_draft", {"ids": odd})
        assert target["ids"] == sorted(expected), odd
        out = dsvc.discard_draft("gary", ids=odd)                       # the service reads the same list
        assert sorted(out["discarded"] + out.get("not_found", []) + [x["id"] for x in out.get("already_dealt_with", [])]) \
            == sorted(expected), odd


def test_the_cap_counts_ids_after_duplicates_are_removed(dsvc):
    ids = _drafts(dsvc, n=1)
    assert dsvc.discard_draft("gary", ids=[ids[0]] * 80)["discarded"] == ids
