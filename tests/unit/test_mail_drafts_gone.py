"""14 Dec: a draft sent (or deleted) from the mail app stops being "ready to send" in Logos.

A household member opened a saved draft, pressed Open Gmail, sent it there, and came back to Logos: Notifications still
said the reply was ready to send. Now (gateway/mail_service.py ``_check_drafts``): each refresh of a mailbox looks for
its open drafts there; one no longer there is 'sent' when its conversation has something in Sent since it was saved,
else 'gone', but only when it was missing at two checks some minutes apart (and, for Gmail, no draft of its
conversation is left in Drafts: one changed in Gmail itself may come back under another Message-ID). A saved draft
answered since is no notification (mail_connect.draft_items). Coming back from the mail app checks that one draft at
once (``draft_check``). Fake Graph and IMAP: nothing here talks to a mail provider.
"""
import email
import email.message
from datetime import timedelta

import pytest

from tests.unit.test_mail_send import Graph, Imap, make, saved, ms, G, B, ALEX, ROBIN  # noqa: F401
from tests.unit.test_mail_service import row
from gateway import mail_connect


def later(monkeypatch, seconds):
    t = ms.now() + timedelta(seconds=seconds)
    monkeypatch.setattr(ms, "now", lambda: t)


def sent_copy(svc, box, thread, person, id_):
    """What the next refresh copies from Sent: a message in that conversation, just after the draft was saved."""
    svc.store.put([{**row(id_, folder="sent", thread=thread, frm="me@example.test", subject="Re: x"),
                    "date": ms.iso(ms.now() + timedelta(seconds=30)), "person": person, "box": box}])


def state(svc, key):
    return svc.store.query("SELECT state FROM drafts WHERE key = ?", (key,))[0]["state"]


# ── Outlook ───────────────────────────────────────────────────────────────────────────────────

def test_outlook_draft_sent_from_the_mail_app_becomes_sent(tmp_path):
    svc = make(tmp_path)
    key = saved(svc)
    assert svc._check_drafts(G) == {key: "present"}
    svc.http.drafts.pop("DRAFT1")                                  # sent from Outlook: no longer a draft under its id
    sent_copy(svc, G, "registry", "alex", "o:50")
    assert svc._check_drafts(G) == {key: "sent"}
    listed = svc.drafts_list("alex")["drafts"][0]
    assert listed["state"] == "sent" and listed["sent"]
    assert mail_connect.draft_items(svc.drafts_list("alex")["drafts"], 0) == []
    assert "sent the reply you drafted" in svc._draft_note(G, "registry", [])


def test_a_deleted_draft_is_gone_only_when_missing_at_two_checks_apart(tmp_path, monkeypatch):
    svc = make(tmp_path)
    key = saved(svc)
    svc.http.drafts.pop("DRAFT1")                                  # deleted, nothing in Sent
    assert svc._check_drafts(G) == {key: "missed"}
    assert svc._check_drafts(G) == {key: "missed"} and state(svc, key) == "saved"     # moments later: still saved
    later(monkeypatch, ms.DRAFT_MISS_S + 1)
    assert svc._check_drafts(G) == {key: "gone"} and state(svc, key) == "gone"


def test_found_again_forgets_the_miss(tmp_path, monkeypatch):
    svc = make(tmp_path)
    key = saved(svc)
    kept = svc.http.drafts.pop("DRAFT1")
    assert svc._check_drafts(G) == {key: "missed"}
    svc.http.drafts["DRAFT1"] = kept                               # the mailbox answered oddly once
    assert svc._check_drafts(G) == {key: "present"}
    later(monkeypatch, ms.DRAFT_MISS_S + 1)
    assert svc._check_drafts(G) == {key: "present"} and state(svc, key) == "saved"


def test_a_mailbox_that_does_not_answer_changes_nothing(tmp_path, monkeypatch):
    svc = make(tmp_path)
    key = saved(svc)
    real = svc.http.__call__
    svc.mailboxes[G]["client"].http = lambda m, u, h, b=None: (503, b"{}") if m == "GET" and "isDraft" in u else real(m, u, h, b)
    later(monkeypatch, 10 * ms.DRAFT_MISS_S)
    assert svc._check_drafts(G) == {} and state(svc, key) == "saved"


def test_only_open_drafts_are_looked_at(tmp_path):
    """Replaced, discarded, sent or one being sent from Logos: never touched (c60298c9's 'replaced' stays)."""
    svc = make(tmp_path)
    keys = [saved(svc) for _ in range(4)]
    for k, st in zip(keys, ("replaced", "discarded", "waiting", "sending")):
        svc._set(k, state=st)
    svc.http.drafts.clear()
    sent_copy(svc, G, "registry", "alex", "o:51")
    assert svc._check_drafts(G) == {}
    assert [state(svc, k) for k in keys] == ["replaced", "discarded", "waiting", "sending"]


def test_a_new_email_sent_from_the_mail_app_is_found_by_its_own_conversation(tmp_path):
    svc = make(tmp_path)
    out = svc.draft_write("alex", None, "Hello there", "Plans", "friend@example.test", "", "alex@hotmail.example")
    key = out.get("key") or out.get("draft") or svc.drafts_list("alex")["drafts"][0]["key"]
    real = svc.http.__call__

    def graph(method, url, headers, body=None):          # Graph tells the draft's conversation
        status, raw = real(method, url, headers, body)
        if method == "GET" and "conversationId" in url and status == 200:
            raw = raw[:-1] + b', "conversationId": "conv-new"}'
        return status, raw
    svc.mailboxes[G]["client"].http = graph
    assert svc._check_drafts(G) == {key: "present"}
    svc.http.drafts.clear()
    sent_copy(svc, G, "conv-new", "alex", "o:52")
    assert svc._check_drafts(G) == {key: "sent"}


def test_sync_checks_the_drafts_after_copying_sent(tmp_path):
    svc = make(tmp_path)
    key = saved(svc)
    client = svc.mailboxes[G]["client"]
    copies = {"inbox": [], "sent": []}
    client.fetch = lambda folder, since, known=(), until=None: [dict(r) for r in copies[folder]]
    client.unread_ids = lambda since: None
    svc.sync(G)
    assert state(svc, key) == "saved"
    svc.http.drafts.pop("DRAFT1")
    copies["sent"] = [{**row("o:60", folder="sent", thread="registry", frm="alex@hotmail.example", subject="RE: x"),
                       "date": ms.iso(ms.now() + timedelta(seconds=30))}]
    svc.sync(G)
    assert state(svc, key) == "sent"


def test_a_failing_check_never_fails_the_sync(tmp_path):
    svc = make(tmp_path)
    saved(svc)
    client = svc.mailboxes[G]["client"]
    client.fetch = lambda folder, since, known=(), until=None: []
    client.unread_ids = lambda since: None

    def boom(_wanted):
        raise RuntimeError("down")
    client.drafts_present = boom
    svc.sync(G)
    assert svc.meta(G, "synced")


# ── coming back from the mail app ────────────────────────────────────────────────────────────

def test_check_after_the_mail_app_copies_sent_then_answers(tmp_path):
    svc = make(tmp_path)
    key = saved(svc)
    client = svc.mailboxes[G]["client"]
    copies = {"inbox": [], "sent": []}
    client.fetch = lambda folder, since, known=(), until=None: [dict(r) for r in copies[folder]]
    client.unread_ids = lambda since: None
    assert svc.draft_check("alex", key) == {"key": key, "state": "saved", "pending": True}
    svc.http.drafts.pop("DRAFT1")
    copies["sent"] = [{**row("o:61", folder="sent", thread="registry", frm="alex@hotmail.example", subject="RE: x"),
                       "date": ms.iso(ms.now() + timedelta(seconds=30))}]
    assert svc.draft_check("alex", key) == {"key": key, "state": "sent", "pending": False}
    with pytest.raises(ms.Refused):
        svc.draft_check("robin", key)                              # only their own


def test_check_op_on_the_drafts_endpoint(tmp_path):
    import threading
    from http.server import ThreadingHTTPServer
    from tests.unit.test_mail_send import post
    svc = make(tmp_path)
    key = saved(svc)
    server = ThreadingHTTPServer(("127.0.0.1", 0), ms.make_handler(svc))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        port = server.server_address[1]
        assert post(port, "/drafts", "tg", {"op": "check", "key": key})[0] == 401      # never an agent
        status, out = post(port, "/drafts", ALEX, {"op": "check", "key": key})
        assert status == 200 and out["pending"] is True
    finally:
        server.shutdown()


# ── Notifications: a saved draft answered since is not waiting ───────────────────────────────

def test_answered_draft_is_no_notification(tmp_path):
    svc = make(tmp_path)
    key = saved(svc)
    assert [i["id"] for i in mail_connect.draft_items(svc.drafts_list("alex")["drafts"], 0)] == [f"maildraft:{key}"]
    sent_copy(svc, G, "registry", "alex", "o:53")                  # they replied from the mail app; draft still there
    listed = svc.drafts_list("alex")["drafts"]
    assert listed[0]["answered"] and listed[0]["state"] == "saved"
    assert mail_connect.draft_items(listed, 0) == []
    assert svc.draft_check("alex", key)["pending"] is False


# ── Gmail ─────────────────────────────────────────────────────────────────────────────────────

class GmailDrafts(Imap):
    """Drafts with Gmail's conversation ids (X-GM-THRID) as Gmail gives them."""

    def __init__(self):
        super().__init__()
        self.threads = {}                                           # uid -> X-GM-THRID

    def append(self, folder, flags, when, message):
        out = super().append(folder, flags, when, message)
        self.threads[str(self.n)] = "99" if b"In-Reply-To" in message else "777"
        return out

    def uid(self, cmd, *args):
        if cmd == "SEARCH" and "X-GM-THRID" in args:
            t = args[-1]
            return "OK", [" ".join(u for u in sorted(self.drafts) if self.threads.get(u) == t).encode()]
        if cmd == "FETCH" and args[1] == "(X-GM-THRID)":
            return "OK", [f"1 (X-GM-THRID {self.threads.get(args[0], '')} UID {args[0]})".encode()]
        return super().uid(cmd, *args)


def gmail_saved(svc):
    return saved(svc, agent="robin", mid=f"{B}:g:inbox:21", body="Oui, avec plaisir.")


def test_gmail_draft_sent_from_gmail_becomes_sent(tmp_path):
    svc = make(tmp_path, imap=GmailDrafts())
    key = gmail_saved(svc)
    assert svc._check_drafts(B) == {key: "present"}
    svc.imap.drafts.clear()                                         # sent from Gmail
    sent_copy(svc, B, "99", "robin", "g:sent:5")
    assert svc._check_drafts(B) == {key: "sent"}


def test_gmail_draft_changed_in_gmail_is_not_called_gone(tmp_path, monkeypatch):
    """Gmail's own editor may save it again under another Message-ID: still a draft in its conversation, so it stays."""
    svc = make(tmp_path, imap=GmailDrafts())
    key = gmail_saved(svc)
    uid = next(iter(svc.imap.drafts))
    m = email.message_from_bytes(svc.imap.drafts.pop(uid))
    del m["Message-ID"], m["X-Logos-Draft"]
    m["Message-ID"] = "<other@mail.gmail.example>"
    svc.imap.drafts["900"], svc.imap.threads["900"] = m.as_bytes(), "99"
    for _ in range(3):
        assert svc._check_drafts(B) == {key: "present"}
        later(monkeypatch, ms.DRAFT_MISS_S + 1)
    assert state(svc, key) == "saved"


def test_gmail_new_email_edited_in_gmail_is_found_by_the_conversation_it_was_seen_in(tmp_path, monkeypatch):
    svc = make(tmp_path, imap=GmailDrafts())
    svc.draft_write("robin", None, "Hello", "Plans", "friend@example.test", "", "robin@gmail.example")
    key = svc.drafts_list("robin")["drafts"][0]["key"]
    assert svc._check_drafts(B) == {key: "present"}                 # seen in conversation 777
    uid = next(iter(svc.imap.drafts))
    raw = svc.imap.drafts.pop(uid).replace(b"Message-ID: <", b"Message-ID: <changed.")
    svc.imap.drafts["901"], svc.imap.threads["901"] = raw, "777"
    later(monkeypatch, ms.DRAFT_MISS_S + 1)
    assert svc._check_drafts(B) == {key: "present"}
    svc.imap.drafts.clear()                                         # then deleted in Gmail
    assert svc._check_drafts(B) == {key: "missed"}
    later(monkeypatch, 2 * ms.DRAFT_MISS_S + 2)
    assert svc._check_drafts(B) == {key: "gone"}


# ── 22 Dec: sent before the next refresh ───────────────────────────────────────────────────────────────────────────

def test_a_new_gmail_email_sent_before_any_refresh_is_sent_at_the_first_one(tmp_path):
    """Saved, then sent from Gmail minutes later, before a refresh had seen it in Drafts: its conversation was noted
    when it was saved, so the first refresh finds it in Sent."""
    svc = make(tmp_path, imap=GmailDrafts())
    svc.draft_write("robin", None, "Hello", "Plans", "friend@example.test", "", "robin@gmail.example")
    key = svc.drafts_list("robin")["drafts"][0]["key"]
    svc.imap.drafts.clear()                                         # sent from Gmail
    sent_copy(svc, B, "777", "robin", "g:sent:6")
    assert svc._check_drafts(B) == {key: "sent"}
