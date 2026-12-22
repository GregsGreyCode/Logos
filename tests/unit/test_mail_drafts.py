"""E3 step 1: the agent saves a reply draft in its person's mailbox (gateway/mail_service.py mail_save_draft).

Fake Outlook (Graph) and Gmail (IMAP) clients: the draft is threaded to the email it answers, never sent; only the
agent's own person's mailboxes; only where the person switched drafts on; a read-only Outlook sign-in says to
reconnect; at most DRAFTS_PER_DAY a day; the household's permissions table can take it away.
"""
import email
import email.policy
import importlib.util
import json
import re
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("logos_mail_service_drafts", REPO / "gateway" / "mail_service.py")
ms = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = ms
spec.loader.exec_module(ms)

from tests.unit.test_mail_service import FakeBox, row  # noqa: E402

G, B, G2 = "aaaa0001", "bbbb0001", "aaaa0002"


class GraphHTTP:
    """Microsoft's sign-in and Graph, as far as drafts go. ``grant``: the scopes the sign-in may have."""

    def __init__(self, grant=("Mail.Read", "Mail.ReadWrite"), reply_status=201, header_ok=True):
        self.calls, self.grant, self.reply_status, self.header_ok = [], grant, reply_status, header_ok

    def __call__(self, method, url, headers, body=None):
        self.calls.append((method, url, headers, body))
        if url.endswith("/token"):
            asked = dict(x.split("=", 1) for x in body.decode().split("&"))["scope"]
            if any(s not in self.grant for s in asked.replace("+", " ").split() if s.startswith("Mail.")):
                return 400, json.dumps({"error": "invalid_grant", "error_description": "AADSTS65001"}).encode()
            return 200, json.dumps({"access_token": "W" if "ReadWrite" in asked else "R", "refresh_token": "R2",
                                    "expires_in": 3600}).encode()
        if url.endswith("/createReply") or url.endswith("/createReplyAll"):
            sent = json.loads(body or b"{}")
            if sent and not self.header_ok:
                return 400, b'{"error": {"code": "ErrorInvalidProperty"}}'
            if self.reply_status != 201:
                return self.reply_status, b"{}"
            to = [{"emailAddress": {"address": "clerk@council.example"}}]
            cc = [{"emailAddress": {"address": "ana@example.com"}}] if url.endswith("All") else []
            return 201, json.dumps({"id": "DRAFT/1=", "subject": "RE: Giving notice", "toRecipients": to,
                                    "ccRecipients": cc, "webLink": "https://outlook.live.com/owa/?ItemID=DRAFT"}).encode()
        if method == "POST" and url.endswith("/me/messages"):                # a new email (9 Dec)
            sent = json.loads(body)
            if "internetMessageHeaders" in sent and not self.header_ok:
                return 400, b'{"error": {"code": "ErrorInvalidProperty"}}'
            return 201, json.dumps({"id": "NEW/1=", "subject": sent["subject"], "toRecipients": sent["toRecipients"],
                                    "webLink": "https://outlook.live.com/owa/?ItemID=NEW"}).encode()
        if method == "PATCH":
            return 200, json.dumps({"id": "DRAFT/1=", "subject": json.loads(body).get("subject") or "RE: Giving notice",
                                    "webLink": "https://outlook.live.com/owa/?ItemID=DRAFT"}).encode()
        return 404, b"{}"


class DraftIMAP:
    """Gmail over IMAP: the original's headers, and Drafts."""

    def __init__(self, orig: bytes):
        self.orig, self.appended, self.selected, self.commands = orig, [], [], []

    def login(self, user, pw):
        return "OK", [b""]

    def list(self):
        return "OK", [b'(\\HasNoChildren) "/" "INBOX"', b'(\\HasNoChildren \\Drafts) "/" "[Gmail]/Brouillons"',
                      b'(\\HasNoChildren \\Sent) "/" "[Gmail]/Sent Mail"']

    def select(self, box, readonly=False):
        assert readonly                                      # the original is only looked at
        self.selected.append(box)
        return "OK", [b"1"]

    def uid(self, cmd, *args):
        self.commands.append((cmd,) + args)
        assert cmd == "FETCH" and "BODY.PEEK[HEADER.FIELDS" in args[1]     # never marks it read
        return "OK", [(b"21 (UID 21 BODY[HEADER.FIELDS ...] {100}", self.orig), b")"]

    def append(self, folder, flags, when, message):
        self.appended.append((folder, flags, message))
        return "OK", [b"[APPENDUID 1 9] done"]

    def logout(self):
        pass


def original() -> bytes:
    m = email.message.EmailMessage()
    m["From"] = "Lea <lea@example.fr>"; m["To"] = "robin@gmail.example, sam@example.com"; m["Cc"] = "ana@example.com"
    m["Subject"] = "Repas Noël"; m["Message-ID"] = "<abc@example.fr>"; m["References"] = "<older@example.fr>"
    m.set_content("x")
    return m.as_bytes()


@pytest.fixture
def svc(tmp_path):
    store = ms.Store(str(tmp_path / "mail.db"))
    http = GraphHTTP()
    outlook = ms.Outlook({"client_id": "cid"}, lambda: "R1", lambda t: None, http=http)
    imap = DraftIMAP(original())
    gmail = ms.Gmail({"address": "robin@gmail.example", "app_password": "x"}, connect=lambda: imap)
    s = ms.Service(store, {"alex": {"token": "tg", "person": "alex"}, "robin": {"token": "tb", "person": "robin"}},
                   {G: {"client": outlook, "person": "alex", "kind": "outlook", "address": "alex@hotmail.example",
                        "exclude": [], "drafts": True, "write": True},
                    B: {"client": gmail, "person": "robin", "kind": "gmail", "address": "robin@gmail.example",
                        "exclude": [], "drafts": True, "write": True}},
                   log=lambda m: None)
    store.put([{**row("o:2", thread="registry", frm="clerk@council.example", subject="Giving notice",
                      body="Could you bring both passports?"), "person": "alex", "box": G},
               {**row("o:9", folder="sent", thread="registry", frm="alex@hotmail.example", subject="Re: Giving notice",
                      to="clerk@council.example", hours=5), "person": "alex", "box": G},
               {**row("g:inbox:21", thread="99", frm="lea@example.fr", subject="Repas Noël", to="robin@gmail.example"),
                "person": "robin", "box": B}])
    s.http, s.imap = http, imap
    return s


def test_outlook_draft_is_a_threaded_reply_saved_never_sent(svc):
    out = svc.mail_save_draft("alex", f"{G}:o:2", "Hi,\nYes, both passports. <b>Thanks</b>\nAlex")
    assert out["saved"] is True and out["sent"] is False and "NOT sent" in out["note"]
    assert out["inbox"] == "alex@hotmail.example" and out["to"] == "clerk@council.example"
    assert out["open"] == f"[Open Outlook](/mail/open?box={G})"         # Logos's own link: it opens the app on a phone
    graph = [(m, u, b) for m, u, h, b in svc.http.calls if not u.endswith("/token")]
    # GET: read back (14 Dec); this fake has none. Second GET: its conversation is noted at once (22 Dec).
    assert [m for m, _, _ in graph] == ["POST", "PATCH", "GET", "GET"]
    assert out["verified"] is False and "confirmation" not in out and "couldn't confirm" in out["unconfirmed"]
    assert graph[0][1].endswith("/me/messages/2/createReply")           # a reply to that email: same conversation
    assert json.loads(graph[0][2])["message"]["internetMessageHeaders"] == [{"name": "X-Logos-Draft", "value": "1"}]
    patch = json.loads(graph[1][2])
    assert graph[1][1].endswith("/me/messages/DRAFT%2F1%3D")
    assert patch == {"body": {"contentType": "HTML",
                              "content": "<div>Hi,<br>\nYes, both passports. &lt;b&gt;Thanks&lt;/b&gt;<br>\nAlex</div>"}}
    tokens = [b.decode() for m, u, h, b in svc.http.calls if u.endswith("/token")]
    assert len([t for t in tokens if "Mail.ReadWrite" in t]) == 1      # write scope only to save the draft
    assert not any(re.search(r"/send|sendmail", u, re.I) for _, u, _, _ in svc.http.calls)


def test_a_reply_to_their_own_email_answers_the_last_one_they_received(svc):
    svc.mail_save_draft("alex", f"{G}:o:9", "Done.")
    assert any(u.endswith("/me/messages/2/createReply") for _, u, _, _ in svc.http.calls)


def test_reply_all_and_subject_only_when_asked(svc):
    out = svc.mail_save_draft("alex", f"{G}:o:2", "Yes.", subject="Passports\r\nBcc: x@evil.example", reply_all=True)
    urls = [u for _, u, _, _ in svc.http.calls]
    assert any(u.endswith("/createReplyAll") for u in urls) and out["cc"] == "ana@example.com"
    patch = json.loads([b for m, u, h, b in svc.http.calls if m == "PATCH"][0])
    assert patch["subject"] == "Passports Bcc: x@evil.example"              # one line: nothing slips into headers


def test_outlook_without_the_mark_still_saves(svc):
    svc.http.header_ok = False
    assert svc.mail_save_draft("alex", f"{G}:o:2", "Yes.")["saved"]
    posts = [json.loads(b or b"{}") for m, u, h, b in svc.http.calls if u.endswith("/createReply")]
    assert posts[-1] == {}


def test_gmail_draft_is_appended_to_drafts_threaded_and_flagged(svc):
    out = svc.mail_save_draft("robin", f"{B}:g:inbox:21", "Coucou Lea,\nOui pour le 24 !\nRobin", reply_all=True)
    (folder, flags, raw), = svc.imap.appended
    assert folder == '"[Gmail]/Brouillons"' and flags == "(\\Draft)"
    m = email.message_from_bytes(raw, policy=email.policy.default)
    assert m["In-Reply-To"] == "<abc@example.fr>" and m["References"] == "<older@example.fr> <abc@example.fr>"
    assert m["From"] == "robin@gmail.example" and m["To"] == "lea@example.fr"
    assert m["Cc"] == "sam@example.com, ana@example.com"                 # everyone else, never Robin herself
    assert m["Subject"] == "Re: Repas Noël" and m["X-Logos-Draft"] == "1"
    assert "Oui pour le 24" in m.get_payload(decode=True).decode() and "x" != m.get_payload(decode=True).decode().strip()
    assert out["sent"] is False
    # 13 Dec: not Gmail's web page (a phone opened the browser): Logos's own link, which opens the Gmail app on a
    # phone; no address in it. The note names the Drafts folder and asks for the link at the end.
    assert out["open"] == f"[Open Gmail](/mail/open?box={B})" and "@" not in out["open"]
    assert "Drafts folder of robin@gmail.example" in out["note"] and "`open` link exactly as given" in out["note"]
    new = svc.mail_save_draft("robin", "", "Bonjour", to="lea@example.fr", subject="Noël")
    assert new["open"] == f"[Open Gmail](/mail/open?box={B})" and "Drafts folder of" in new["note"]


def test_gmail_answers_the_sender_only_by_default(svc):
    svc.mail_save_draft("robin", f"{B}:g:inbox:21", "Oui !")
    m = email.message_from_bytes(svc.imap.appended[0][2])
    assert m["To"] == "lea@example.fr" and m["Cc"] is None


def test_gmail_refuses_when_the_email_moved(svc):
    svc.imap.orig = original().replace(b"lea@example.fr", b"someone@else.example")
    with pytest.raises(ms.Refused, match="no longer where it was"):
        svc.mail_save_draft("robin", f"{B}:g:inbox:21", "Oui !")
    assert svc.imap.appended == []


def test_only_its_own_persons_mailboxes(svc):
    for mid in (f"{B}:g:inbox:21", "g:inbox:21"):
        with pytest.raises(ms.Refused, match="no email with that id"):
            svc.mail_save_draft("alex", mid, "Hello")
    assert svc.imap.appended == []


def test_the_switch_off_refuses(svc):
    svc.mailboxes[G]["drafts"] = False
    with pytest.raises(ms.Refused, match="has not let you save drafts in alex@hotmail.example"):
        svc.mail_save_draft("alex", f"{G}:o:2", "Hello")
    assert svc.drafts_state("alex", G) == "off"
    assert "turned saving drafts off for this inbox" in svc.mail_thread("alex", f"{G}:o:2")["note"]
    assert not [u for _, u, _, _ in svc.http.calls if "graph" in u]


def test_a_read_only_sign_in_says_reconnect(svc):
    svc.mailboxes[G]["write"] = False
    with pytest.raises(ms.Refused, match="connected read-only: reconnect it in Settings › Email"):
        svc.mail_save_draft("alex", f"{G}:o:2", "Hello")
    th = svc.mail_thread("alex", f"{G}:o:2")
    assert th["drafts_here"] == "reconnect" and th["reply_to_id"] == f"{G}:o:2"
    # A sign-in marked able to write that Microsoft refuses Mail.ReadWrite for: the same answer, reading unchanged.
    svc.mailboxes[G]["write"] = True
    svc.http.grant = ("Mail.Read",)
    with pytest.raises(ms.Refused, match="connected read-only"):
        svc.mail_save_draft("alex", f"{G}:o:2", "Hello")
    client = svc.mailboxes[G]["client"]
    assert client.token() == "R"                                         # reading keeps working


def test_mail_thread_says_drafts_are_on(svc):
    th = svc.mail_thread("alex", f"{G}:o:9")
    assert th["drafts_here"] == "on" and "mail_save_draft" in th["note"] and th["reply_to_id"] == f"{G}:o:2"


def test_daily_limit_and_size(svc):
    with pytest.raises(ms.Refused, match="no text"):
        svc.mail_save_draft("alex", f"{G}:o:2", "   ")
    with pytest.raises(ms.Refused, match="too long"):
        svc.mail_save_draft("alex", f"{G}:o:2", "x" * (ms.DRAFT_MAX + 1))
    for _ in range(ms.DRAFTS_PER_DAY):
        svc.mail_save_draft("alex", f"{G}:o:2", "Yes.")
    with pytest.raises(ms.Refused, match="the most in a day"):
        svc.mail_save_draft("alex", f"{G}:o:2", "Yes.")
    assert svc.mail_save_draft("robin", f"{B}:g:inbox:21", "Oui")["saved"]       # per agent
    assert svc.store.query("SELECT COUNT(*) AS n FROM drafts_saved", ())[0]["n"] == ms.DRAFTS_PER_DAY + 1


def test_the_permissions_table_takes_it_away(svc):
    svc.agents["alex"]["drafts"] = "suggest"
    with pytest.raises(ms.Refused, match="permissions do not let you save drafts"):
        svc.mail_save_draft("alex", f"{G}:o:2", "Hello")
    assert svc.mail_thread("alex", f"{G}:o:2")["drafts_here"] == "suggest"
    svc.agents["alex"]["drafts"] = "none"
    assert "do not write or offer one" in svc.mail_thread("alex", f"{G}:o:2")["note"]


def test_over_rpc(svc):
    r = ms.handle_rpc(svc, "alex", {"id": 1, "method": "tools/call", "params": {
        "name": "mail_save_draft", "arguments": {"id": f"{G}:o:2", "body": "Yes."}}})["result"]
    assert not r["isError"] and json.loads(r["content"][0]["text"])["saved"] is True
    tool = next(t for t in ms.TOOLS if t["name"] == "mail_save_draft")
    assert tool["inputSchema"]["required"] == ["body"]                 # id for a reply; to and subject for a new email
    assert set(tool["inputSchema"]["properties"]) == {"id", "body", "subject", "reply_all", "to", "cc", "inbox", "replaces"}


# ── a new email (9 Dec: "save the new email into drafts": the agent could only offer an unrelated conversation) ──

def test_a_new_email_is_saved_in_drafts_never_sent(svc):
    out = svc.mail_save_draft("alex", "", "Afternoon,\nTwo things: the bins and the refund.\nAlex",
                              subject="Bin rota and refund", to="clerk@council.example")
    assert out["saved"] and out["sent"] is False and out["new_email"] and out["to"] == "clerk@council.example"
    assert out["inbox"] == "alex@hotmail.example" and "NOT sent" in out["note"] and "never written to" not in out["note"]
    posts = [(m, u, json.loads(b)) for m, u, _h, b in svc.http.calls if m == "POST" and u.endswith("/me/messages")]
    assert len(posts) == 1 and posts[0][2]["subject"] == "Bin rota and refund"
    assert posts[0][2]["toRecipients"] == [{"emailAddress": {"address": "clerk@council.example"}}]
    assert not any("send" in u.lower() for _m, u, _h, _b in svc.http.calls if "/me/" in u)
    row = svc.store.query("SELECT * FROM drafts WHERE person = ?", ("alex",))[0]
    assert row["reply_to"] == "" and row["ref"] == "NEW/1=" and row["state"] == "saved"
    assert svc.drafts_list("alex")["drafts"][0]["new_email"] is True


def test_a_new_email_to_someone_new_says_so_and_bad_addresses_are_refused(svc):
    out = svc.mail_save_draft("alex", "", "Hello", subject="Hello", to="Sam <sam@new.example>")
    assert out["to"] == "sam@new.example" and "never written to or heard from sam@new.example" in out["note"]
    for kw, words in (({"to": "the council"}, "not an email address"), ({"to": ""}, "Give `id`"),
                      ({"to": "a@b.example", "subject": ""}, "needs a subject"),
                      ({"to": ", ".join(f"p{i}@b.example" for i in range(6))}, "at most 5")):
        with pytest.raises(ms.Refused, match=words):
            svc.mail_save_draft("alex", "", "Hello", **{"subject": "Hi", **kw})


def test_a_new_email_from_gmail_and_only_where_drafts_are_on(svc):
    out = svc.mail_save_draft("robin", "", "Coucou", subject="Samedi", to="lea@example.fr", cc="ana@example.com")
    folder, flags, raw = svc.imap.appended[-1]
    msg = email.message_from_bytes(raw)
    assert out["saved"] and folder == '"[Gmail]/Brouillons"' and "Draft" in flags
    assert msg["To"] == "lea@example.fr" and msg["Cc"] == "ana@example.com" and msg["Subject"] == "Samedi"
    assert msg["In-Reply-To"] is None and msg["X-Logos-Draft"] == "1"
    svc.mailboxes[G]["drafts"] = False
    with pytest.raises(ms.Refused, match="has not let you save drafts"):
        svc.mail_save_draft("alex", "", "Hello", subject="Hi", to="clerk@council.example")


def test_no_agent_has_a_way_to_send():
    """Since E3 step 2 a person can send a draft from their own Logos screen (tests/unit/test_mail_send.py); nothing
    an agent can call sends, deletes or moves, and saving a draft still cannot reach a send request."""
    names = [t["name"] for t in ms.TOOLS]
    assert not [n for n in names if "send" in n or "delete" in n or "move" in n]
    # Graph requests that change a draft go through Outlook._write, which only takes /me/messages/ and never /send.
    box = ms.Outlook({"client_id": "cid"}, lambda: "R1", lambda t: None, http=GraphHTTP())
    with pytest.raises(ms.Refused, match="only saves drafts"):
        box._write("POST", ms.GRAPH + "/me/messages/X/send", {})
    with pytest.raises(ms.Refused, match="only saves drafts"):
        box._write("POST", ms.GRAPH + "/me/sendMail", {})
    for scope in (ms.SCOPES, ms.WRITE_SCOPES):
        assert "Send" not in scope


def test_build_reads_the_switch_and_the_scope(tmp_path):
    B2 = "bbbb0002"
    cfg = {"agents": {"alex": {"token": "t", "person": "alex"}},
           "mailboxes": {G: {"kind": "outlook", "person": "alex", "address": "g@hotmail.example", "client_id": "c",
                             "refresh_token": "r", "drafts": True},
                         G2: {"kind": "outlook", "person": "alex", "address": "h@hotmail.example", "client_id": "c",
                              "refresh_token": "r", "scope": "https://graph.microsoft.com/Mail.ReadWrite"},
                         B: {"kind": "gmail", "person": "alex", "address": "g@gmail.example", "app_password": "x",
                             "drafts": True},
                         B2: {"kind": "gmail", "person": "alex", "address": "h@gmail.example", "app_password": "x",
                              "drafts": False}}}
    s = ms.build(cfg, str(tmp_path))
    assert (s.mailboxes[G]["drafts"], s.mailboxes[G]["write"]) == (True, False)       # connected before 4 Dec
    # 13 Dec: a switch never touched (no "drafts") is on; only the person's own off is off.
    assert (s.mailboxes[G2]["drafts"], s.mailboxes[G2]["write"]) == (True, True)
    assert (s.mailboxes[B]["drafts"], s.mailboxes[B]["write"]) == (True, True)
    assert [s.drafts_state("alex", b) for b in (G, G2, B, B2)] == ["reconnect", "on", "on", "off"]


def test_the_persons_email_page_lists_conversations_and_opens_one_with_its_draft(svc):
    """The Email page (9 Dec): the person's recent conversations, and one of them in full with its waiting draft."""
    svc.store.put([{**row("o:20", thread="keys", frm="sam@example.org", subject="Keys for the weekend?",
                          body="Could you leave the keys with me on Friday?", to="alex@hotmail.example", hours=1),
                    "person": "alex", "box": G}])
    out = svc.inbox_view("alex")
    mine = [e for e in out["conversations"] if e["id"] == f"{G}:o:20"]
    assert out["mailboxes"] == 1 and len(mine) == 1 and mine[0]["draft"] == "" and mine[0]["inbox"] == "alex@hotmail.example"
    assert mine[0]["snippet"].startswith("Could you leave the keys") and mine[0]["suggestion"] in ("reply", "maybe", "no")
    svc.mail_save_draft("alex", f"{G}:o:20", "Yes, Friday is fine.\nAlex")
    key = svc.drafts_list("alex")["drafts"][0]["key"]
    assert [e["draft"] for e in svc.inbox_view("alex")["conversations"] if e["id"] == f"{G}:o:20"] == [key]
    conv = svc.conversation("alex", f"{G}:o:20")
    assert conv["draft"] == key and conv["subject"] == "Keys for the weekend?" and conv["inbox"] == "alex@hotmail.example"
    assert [m["text"] for m in conv["messages"]] == ["Could you leave the keys with me on Friday?"] and conv["messages"][0]["mine"] is False
    both = svc.conversation("alex", f"{G}:o:2")["messages"]              # the clerk's email and Alex's own answer
    assert sorted(m["mine"] for m in both) == [False, True]
    # Only their own: another person's inbox is neither listed nor opened.
    assert not any(e["inbox"] == "alex@hotmail.example" for e in svc.inbox_view("robin")["conversations"])
    with pytest.raises(ms.Refused, match="no longer in Logos's copy"):
        svc.conversation("robin", f"{G}:o:20")
    assert svc.inbox_view("nobody") == {"conversations": [], "mailboxes": 0}


def test_a_draft_says_when_its_person_has_answered_since(svc):
    """9 Dec: "how does the email function realise if I have replied separately on my phone?" From the Sent folder,
    at the next sync: the conversation no longer needs a reply, and its waiting draft says so."""
    svc.store.put([{**row("o:40", thread="t40", frm="sam@example.org", subject="Lunch?", body="Are you free on Tuesday?",
                          to="alex@hotmail.example", hours=3), "person": "alex", "box": G}])
    svc.mail_save_draft("alex", f"{G}:o:40", "Yes, Tuesday.\nAlex")
    assert svc.drafts_list("alex")["drafts"][0]["answered"] is False
    later = ms.iso(ms.now() + ms.timedelta(minutes=5))
    svc.store.put([{**row("o:41", folder="sent", thread="t40", frm="alex@hotmail.example", subject="Re: Lunch?",
                          to="sam@example.org"), "person": "alex", "box": G, "date": later}])
    assert svc.drafts_list("alex")["drafts"][0]["answered"] is True
    assert [c["suggestion"] for c in svc.inbox_view("alex")["conversations"] if c["id"] == f"{G}:o:40"] == ["no"]


def test_a_person_says_an_email_needs_no_reply_and_takes_it_back(svc):
    """9 Dec: set aside in Logos only; the Email page and the agent's list both leave it; a later email is weighed afresh."""
    svc.store.put([{**row("o:40", thread="keys2", frm="sam@example.org", subject="Could you bring the keys?",
                          body="Could you bring the keys on Friday? Can you confirm?", to="alex@hotmail.example", hours=1),
                    "person": "alex", "box": G}])
    one = lambda: [e for e in svc.inbox_view("alex")["conversations"] if e["id"] == f"{G}:o:40"][0]
    asked = lambda: [e["id"] for e in svc.mail_needs_reply("alex")["emails"]] if "emails" in svc.mail_needs_reply("alex") else None
    was = one()["suggestion"]
    assert was in ("reply", "maybe") and "set_aside" not in one()
    assert svc.needs_set("alex", f"{G}:o:40", False) == {"ok": True, "needs": False}
    assert one()["suggestion"] == "no" and one()["set_aside"] is True and one()["was"] == was
    assert f"{G}:o:40" not in json.dumps(svc.mail_needs_reply("alex"))
    svc.needs_set("alex", f"{G}:o:40", True)
    assert one()["suggestion"] == was and "set_aside" not in one()
    for who, mid, needs in (("robin", f"{G}:o:40", False), ("alex", f"{G}:nothing", False), ("alex", f"{G}:o:40", "no")):
        with pytest.raises(ms.Refused):
            svc.needs_set(who, mid, needs)


def test_an_email_that_came_back_is_not_delivered_until_it_is_sent_again(svc):
    """10 Dec: a reply bounced and the page showed the mail system's note as one more email to answer."""
    svc.store.put([{**row("o:30", thread="keys", frm="pat@example.org", subject="Keys", body="Could you leave the keys?", hours=6),
                    "person": "alex", "box": G},
                   {**row("o:31", folder="sent", thread="keys", frm="alex@hotmail.example", subject="RE: Keys", to="pat@example.org",
                          body="Yes, under the mat.", hours=5), "person": "alex", "box": G},
                   {**row("o:32", thread="keys", frm="postmaster@outlook.example", subject="Undeliverable: RE: Keys",
                          body="Delivery has failed to these recipients.", hours=4, automated=True), "person": "alex", "box": G}])
    entry = next(e for e in svc.inbox_view("alex")["conversations"] if e["id"] == f"{G}:o:32")
    assert entry["suggestion"] == "failed"
    conv = svc.conversation("alex", f"{G}:o:32")
    assert [bool(m.get("bounce")) for m in conv["messages"]] == [False, False, True]
    assert conv["failed"] == {"text": "Yes, under the mat.", "to": "pat@example.org", "cc": "", "subject": "RE: Keys", "reply_to": f"{G}:o:30"}
    # Send again answers the email first answered, never the mail system
    key = svc.draft_write("alex", f"{G}:o:32", "Yes, under the mat.")["key"]
    assert svc.store.query("SELECT reply_to FROM drafts WHERE key = ?", (key,))[0]["reply_to"] == "o:30"
    assert "failed" not in svc.conversation("alex", f"{G}:o:32")              # the draft is what the page shows now
    # sent again since: no longer marked
    svc.store.execute("DELETE FROM drafts WHERE key = ?", (key,))
    svc.store.put([{**row("o:33", folder="sent", thread="keys", frm="alex@hotmail.example", subject="RE: Keys", to="pat@example.org",
                          body="Yes, under the mat.", hours=1), "person": "alex", "box": G}])
    assert next(e for e in svc.inbox_view("alex")["conversations"] if e["id"] == f"{G}:o:32")["suggestion"] != "failed"
    assert "failed" not in svc.conversation("alex", f"{G}:o:32")
    assert ms.is_bounce({"from_addr": "mailer-daemon@googlemail.example", "subject": "Delivery Status Notification (Failure)"})
    assert ms.is_bounce({"from_addr": "mailer-daemon@googlemail.example", "subject": "Address not found"})
    assert not ms.is_bounce({"from_addr": "pat@example.org", "subject": "Undeliverable parcel"})


def test_a_shop_writing_about_an_order_is_automatic_even_without_headers():
    """11 Dec: an order confirmation from ebay@ebay.com stood in Needs you as "May need a reply"."""
    from gateway import mail_service as ms
    kind = lambda frm, subject="Hello": ms.sender_kind({"from_addr": frm, "subject": subject, "body": "Look out for it. Any questions?"}, {"alex@example.org"}, {})[0]
    assert kind("shop@shop.example") == "automated" and kind("market@market.co.example") == "automated"
    assert kind("pat@example.org", "Order confirmed: a lamp") == "automated" and kind("pat@example.org", "Your order has been dispatched") == "automated"
    assert kind("pat@example.org", "Reset your password") == "automated" and kind("pat@example.org", "Your receipt from the cafe") == "automated"
    assert kind("pat@example.org", "Lunch on Friday?") == "person" and kind("pat@example.org", "Can you confirm the order of play?") == "person"
    assert kind("al@al.example") == "person"                 # two letters: too short to be a company's own name


def test_the_agent_is_told_a_new_email_needs_no_earlier_email():
    """11 Dec: asked to "add it to my drafts" for a new email, an agent said it had no tool for a draft without an
    email to reply to, and never called mail_save_draft."""
    import pathlib
    tool = next(t for t in ms.TOOLS if t["name"] == "mail_save_draft")
    assert "brand-new email" in tool["description"] and "needs no earlier email" in tool["description"]
    assert tool["inputSchema"]["properties"]["id"]["description"].startswith("Optional.")
    soul = " ".join((pathlib.Path(__file__).resolve().parents[2] / "souls/_shared/mail.md").read_text().split())
    assert "A new email needs no earlier email." in soul and "Never say you cannot save a new email" in soul


def test_the_agent_sets_an_email_aside_when_its_person_says_so(svc):
    """11 Dec: told twice that an email needed no reply, an agent called mail_calendar_done and said it was marked."""
    older = {**row("o:50", thread="cater", frm="sam@example.org", subject="Final numbers?",
                   body="Could you confirm the final numbers? Can you let us know?", to="alex@hotmail.example", hours=30),
             "person": "alex", "box": G}
    newest = {**row("o:51", thread="cater", frm="sam@example.org", subject="RE: Final numbers?",
                    body="Could you confirm the final numbers by April? Can you let us know?", to="alex@hotmail.example",
                    hours=2), "person": "alex", "box": G}
    svc.store.put([older, newest])
    listed = lambda: [e["id"] for e in svc.mail_needs_reply("alex")["emails"]]
    assert f"{G}:o:51" in listed()
    out = svc.mail_no_reply("alex", f"{G}:o:50")                  # an older email of it: the conversation is meant
    assert out["done"] is True and out["needs_reply"] is False and f"{G}:o:51" not in listed()
    assert [c["set_aside"] for c in svc.inbox_view("alex")["conversations"] if c["id"] == f"{G}:o:51"] == [True]
    assert svc.mail_no_reply("alex", f"{G}:o:51", undo=True)["needs_reply"] is True and f"{G}:o:51" in listed()
    for who, mid in (("robin", f"{G}:o:51"), ("alex", f"{G}:nothing")):   # another person's agent; no such email
        with pytest.raises(ms.Refused):
            svc.mail_no_reply(who, mid)
    r = ms.handle_rpc(svc, "alex", {"id": 1, "method": "tools/call",
                                    "params": {"name": "mail_no_reply", "arguments": {"id": f"{G}:o:51"}}})
    assert r["result"]["isError"] is False and f"{G}:o:51" not in listed()
    assert svc.http.calls == []                                   # nothing in the mailbox changed
