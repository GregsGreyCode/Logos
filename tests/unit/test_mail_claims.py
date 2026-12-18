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
    assert "`discard_draft` with `ids`" in cal and "never \"in your inbox\"" in cal
    assert "unless the tool call for it returned in this same answer and said so" in judge
    assert 'never "out of your inbox"' in judge and "which page, which button" in judge


def test_mail_tools_say_exactly_what_changed(svc):
    svc.mail_for_calendar("gary")                                  # the first call switches it on
    o = svc.mail_calendar_done("gary", ["nonsense"])
    assert o["done"] == 0 and "read for dates" in o["say"] and "Nothing your person sees changed" in o["say"]
    assert "Never tell them it was marked or done" in o["say"]
    tools = {t["name"]: t["description"] for t in ms.TOOLS}
    assert "never say anything was marked or done" in tools["mail_calendar_done"]
    assert "not for draft calendar events (discard_draft)" in tools["mail_no_reply"]
    assert "Draft calendar events are not emails" in tools["mail_needs_reply"]
    assert "Never report it" in svc.mail_for_calendar("gary")["note"]


def test_no_reply_says_it_in_fixed_words(svc):
    svc.store.put([{**row("o:70", thread="t70", frm="sam@example.org", subject="Numbers?",
                          body="Could you confirm the numbers? Can you let us know?", to="gary@hotmail.example", hours=2),
                    "person": "gary", "box": G}])
    out = svc.mail_no_reply("gary", f"{G}:o:70")
    assert out["say"] == "Set aside: off the needs-a-reply list. Nothing in the mailbox changed."
    assert svc.mail_no_reply("gary", f"{G}:o:70", undo=True)["say"] == "Back on the needs-a-reply list. Nothing in the mailbox changed."


def _drafts(d, who="gary", n=3):
    return [d.propose_event(who, "personal", f"Thing {i}", f"2026-12-0{i + 2} 09:00", source="email from Example Goods",
                            sender=f"a{i}@x.example", sure=False)["draft"]["id"] for i in range(n)]


def test_discard_several_drafts_at_once(dsvc):
    ids = _drafts(dsvc)
    out = dsvc.discard_draft("gary", ids=ids[:2] + ["nope"])
    assert out["discarded"] == ids[:2] and out["count"] == 2 and out["not_found"] == ["nope"]
    assert out["say"].startswith("Discarded 2 draft events: Thing 0; Thing 1.") and "no email changed" in out["say"]
    assert "1 not found" in out["say"]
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
    assert out["discarded"] == ids[0] and out["say"].startswith("Discarded 1 draft event: Thing 0.")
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
    a, b = _drafts(dsvc, n=2)
    assert dsvc.accept_draft("gary", a)["say"] == "Added to the calendar: Thing 0. It is no longer a draft."
    assert dsvc.undo_draft("gary", a)["say"] == "Taken out of the calendar again: Thing 0."


def test_discard_is_audited_and_described_for_several(dsvc):
    ids = _drafts(dsvc, n=2)
    logged = []
    dsvc.log = logged.append
    dsvc.discard_draft("gary", ids=ids)
    assert logged == ["gary discard_draft 2 of 2"]
    tool = next(t for t in cs.TOOLS if t["name"] == "discard_draft")
    assert "ids" in tool["inputSchema"]["properties"] and "mail_no_reply" in tool["description"]
