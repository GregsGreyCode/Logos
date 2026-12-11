"""E3 step 2: a person sends a draft their agent saved, from their own Logos screen (gateway/mail_service.py).

The rule: no agent can send. Only a person's own screens reach ``/drafts`` (a token made from Logos's key for that
person; every agent token is refused there), the draft sent is the one the person was shown (its version is checked
against the mailbox when Send is pressed and again after the Undo wait), a recipient outside the conversation needs a
second yes, and the sending waits UNDO_S seconds. Fake Graph, IMAP and SMTP: nothing here talks to a mail provider.
"""
import email
import email.policy
import importlib.util
import json
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("logos_mail_service_send", REPO / "gateway" / "mail_service.py")
ms = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = ms
spec.loader.exec_module(ms)

from tests.unit.test_mail_service import row  # noqa: E402


@pytest.fixture(autouse=True)
def sending_on(monkeypatch):
    """These are the rules of sending from Logos. It is off for every mailbox since 11 Dec (SEND_FROM_LOGOS): on here,
    so they stay tested for the day it is switched back; the last test below is the service as it ships."""
    monkeypatch.setattr(ms, "SEND_FROM_LOGOS", True)

G, B = "aaaa0001", "bbbb0001"
ALEX, ROBIN = "p" * 40, "q" * 40                      # the people's own tokens (Logos's screens)


class Graph:
    """Microsoft's sign-in and Graph with one mailbox's Drafts. ``grant``: what the sign-in was given."""

    def __init__(self, grant=("Mail.Read", "Mail.ReadWrite", "Mail.Send")):
        self.calls, self.grant, self.drafts, self.sent, self.n = [], grant, {}, [], 0

    def __call__(self, method, url, headers, body=None):
        self.calls.append((method, url, headers, body))
        if url.endswith("/token"):
            asked = dict(x.split("=", 1) for x in body.decode().split("&"))["scope"].replace("+", " ").split()
            if any(s not in self.grant for s in asked if s.startswith("Mail.")):
                return 400, b'{"error": "invalid_grant"}'
            return 200, json.dumps({"access_token": "S" if "Mail.Send" in asked else "W" if "Mail.ReadWrite" in asked
                                    else "R", "refresh_token": "R2", "expires_in": 3600}).encode()
        if url.endswith("/createReply") or url.endswith("/createReplyAll"):
            self.n += 1
            did = f"DRAFT{self.n}"
            self.drafts[did] = {"to": ["clerk@council.example"], "cc": [], "bcc": [], "subject": "RE: Giving notice",
                                "text": ""}
            return 201, json.dumps({"id": did, "subject": "RE: Giving notice",
                                    "toRecipients": [{"emailAddress": {"address": "clerk@council.example"}}]}).encode()
        if method == "POST" and url.endswith("/me/messages"):            # a new email
            self.n += 1
            did, new = f"DRAFT{self.n}", json.loads(body)
            who = lambda k: [r["emailAddress"]["address"] for r in new.get(k) or []]
            self.drafts[did] = {"to": who("toRecipients"), "cc": who("ccRecipients"), "bcc": [], "subject": new["subject"],
                                "text": ms.plain(new["body"]["content"])}
            return 201, json.dumps({"id": did, "subject": new["subject"]}).encode()
        did = re.search(r"/me/messages/([^/?]+)", url).group(1)
        if did not in self.drafts:
            return 404, b"{}"
        d = self.drafts[did]
        if method == "GET":
            assert headers["Authorization"] == "Bearer R"
            def people(key):
                return [{"emailAddress": {"address": a}} for a in d[key]]
            return 200, json.dumps({"id": did, "isDraft": True, "subject": d["subject"],
                                    "body": {"contentType": "text", "content": d["text"]},
                                    "toRecipients": people("to"), "ccRecipients": people("cc"),
                                    "bccRecipients": people("bcc")}).encode()
        if method == "PATCH":
            assert headers["Authorization"] == "Bearer W"
            change = json.loads(body)
            if "subject" in change:
                d["subject"] = change["subject"]
            if "body" in change:
                d["text"] = ms.plain(change["body"]["content"])
            for k, f in (("toRecipients", "to"), ("ccRecipients", "cc")):
                if k in change:
                    d[f] = [r["emailAddress"]["address"] for r in change[k]]
            return 200, json.dumps({"id": did, "subject": d["subject"]}).encode()
        if method == "DELETE":
            assert headers["Authorization"] == "Bearer W"
            del self.drafts[did]
            return 204, b""
        if method == "POST" and url.endswith("/send"):
            assert headers["Authorization"] == "Bearer S"          # only ever with the Mail.Send token
            self.sent.append({**self.drafts.pop(did), "id": did})
            return 202, b""
        return 400, b"{}"


class Imap:
    """Gmail over IMAP: one original email in INBOX, and Drafts."""

    def __init__(self):
        m = email.message.EmailMessage()
        m["From"] = "Lea <lea@example.fr>"; m["To"] = "robin@gmail.example"; m["Subject"] = "Repas"
        m["Message-ID"] = "<abc@example.fr>"; m["References"] = "<older@example.fr>"
        m.set_content("x")
        self.orig, self.drafts, self.n, self.folder, self.log = m.as_bytes(), {}, 100, "", []

    def login(self, user, pw):
        return "OK", [b""]

    def list(self):
        return "OK", [b'(\\HasNoChildren) "/" "INBOX"', b'(\\HasNoChildren \\Drafts) "/" "[Gmail]/Drafts"',
                      b'(\\HasNoChildren \\Sent) "/" "[Gmail]/Sent Mail"']

    def select(self, box, readonly=False):
        self.folder = box
        return "OK", [b"1"]

    def uid(self, cmd, *args):
        self.log.append((cmd,) + args)
        if cmd == "SEARCH":
            want = args[-1].strip('"')
            hits = [u for u, raw in self.drafts.items() if email.message_from_bytes(raw)["Message-ID"] == want]
            return "OK", [" ".join(sorted(hits)).encode()]
        if cmd == "FETCH":
            assert "BODY.PEEK" in args[1]
            raw = self.orig if self.folder == "INBOX" else self.drafts.get(args[0], b"")
            return "OK", [(b"1 (BODY[] {1}", raw), b")"] if raw else [b""]
        if cmd == "STORE":
            return "OK", [b""]
        if cmd == "EXPUNGE":
            self.drafts.pop(args[0], None)
            return "OK", [b""]
        raise AssertionError(cmd)

    def append(self, folder, flags, when, message):
        assert folder == '"[Gmail]/Drafts"' and "\\Draft" in flags
        self.n += 1
        self.drafts[str(self.n)] = message
        return "OK", [b"done"]

    def logout(self):
        pass


class Smtp:
    def __init__(self, fail=None):
        self.fail, self.sent, self.logins = fail, [], []

    def login(self, user, pw):
        self.logins.append(user)

    def send_message(self, msg, from_addr=None, to_addrs=None):
        if self.fail:
            raise self.fail
        self.sent.append((from_addr, list(to_addrs), msg))

    def quit(self):
        pass


@pytest.fixture
def svc(tmp_path):
    return make(tmp_path)


def make(tmp_path, grant=("Mail.Read", "Mail.ReadWrite", "Mail.Send"), smtp=None, scope="Mail.Read Mail.ReadWrite Mail.Send",
         graph=None, imap=None):
    store = ms.Store(str(tmp_path / "mail.db"))
    http = graph or Graph(grant)
    outlook = ms.Outlook({"client_id": "cid"}, lambda: "R1", lambda t: None, http=http)
    imap, smtp = imap or Imap(), smtp or Smtp()
    gmail = ms.Gmail({"address": "robin@gmail.example", "app_password": "x"}, connect=lambda: imap, smtp=lambda: smtp)
    waits = []
    s = ms.Service(store, {"alex": {"token": "tg", "person": "alex"}, "robin": {"token": "tb", "person": "robin"}},
                   {G: {"client": outlook, "person": "alex", "kind": "outlook", "address": "alex@hotmail.example",
                        "exclude": [], "drafts": True, "write": True,
                        "send": ms.may_send({"kind": "outlook", "scope": scope})},
                    B: {"client": gmail, "person": "robin", "kind": "gmail", "address": "robin@gmail.example",
                        "exclude": [], "drafts": True, "write": True, "send": True}},
                   log=lambda m: None, people={"alex": ALEX, "robin": ROBIN},
                   later=lambda seconds, work: waits.append((seconds, work)))
    store.put([{**row("o:2", thread="registry", frm="clerk@council.example", subject="Giving notice",
                      to="alex@hotmail.example", body="Could you bring both passports?"), "person": "alex", "box": G},
               {**row("g:inbox:21", thread="99", frm="lea@example.fr", subject="Repas", to="robin@gmail.example"),
                "person": "robin", "box": B}])
    s.http, s.imap, s.smtp, s.waits = http, imap, smtp, waits
    return s


def saved(svc, agent="alex", mid=f"{G}:o:2", body="Yes, I will bring both.\n\nAlex"):
    out = svc.mail_save_draft(agent, mid, body)
    assert out["saved"] and not out["sent"]
    person = svc.person(agent)
    return svc.drafts_list(person)["drafts"][0]["key"]


def run_wait(svc):
    seconds, work = svc.waits.pop(0)
    assert seconds == ms.UNDO_S
    work()


# ── only the person, on their own screen ────────────────────────────────────────────────────────

def post(port, path, token, body):
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=json.dumps(body).encode(), method="POST",
                                 headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, json.load(e)


@pytest.fixture
def served(svc):
    server = ThreadingHTTPServer(("127.0.0.1", 0), ms.make_handler(svc))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield svc, server.server_address[1]
    server.shutdown()


def test_an_agent_token_cannot_reach_the_drafts_endpoint(served):
    svc, port = served
    key = saved(svc)
    view = svc.draft_view("alex", key)
    for token in ("tg", "tb", "", "nonsense"):                      # both agents' own tokens, and none
        for op in ("list", "view", "edit", "discard", "send", "undo"):
            status, out = post(port, "/drafts", token, {"op": op, "key": key, "version": view["version"],
                                                        "confirm_outside": True, "text": "x"})
            assert status == 401, (token, op, out)
    assert not svc.waits and not svc.http.sent and "DRAFT1" in svc.http.drafts
    # ... and the person's token is no agent token: it cannot call a tool.
    status, _ = post(port, "/mcp", ALEX, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert status == 401
    # The person's own screen can.
    status, out = post(port, "/drafts", ALEX, {"op": "view", "key": key})
    assert status == 200 and out["to"] == ["clerk@council.example"] and out["text"].startswith("Yes, I will")
    status, out = post(port, "/drafts", ALEX, {"op": "send", "key": key, "version": "wrong"})
    assert status == 409 and out["code"] == "changed"


def test_a_person_token_that_is_also_an_agents_is_refused(tmp_path):
    s = make(tmp_path)
    s.people["alex"] = "tg" * 20
    s.agents["alex"]["token"] = "tg" * 20
    assert s.person_for_token("tg" * 20) is None
    assert ms.Service(ms.Store(str(tmp_path / "x.db")), {}, {}, log=lambda m: None,
                      people={"alex": "short"}).people == {}        # nothing guessable


def test_there_is_no_tool_and_no_other_way_in():
    src = (REPO / "gateway" / "mail_service.py").read_text()
    assert not [t["name"] for t in ms.TOOLS if re.search("send|delete|move|discard|undo", t["name"])]
    rpc = src[src.index("def handle_rpc"):src.index("def make_handler")]
    assert "draft_send" not in rpc and "send_draft" not in rpc and "_send_due" not in rpc and "draft_" not in rpc
    # The code that sends is called from one place, which is reached only through the Undo wait of draft_send.
    assert len(re.findall(r"\.send_draft\(", src)) == 1 and len(re.findall(r"_send_due\(", src)) == 4      # itself; Send, Send now, a wait taken up after a restart
    assert src.count("SMTP_SSL(") == 1 and src.count("smtp.send_message(") == 1 and "sendMail" not in src
    for scope in (ms.SCOPES, ms.WRITE_SCOPES):
        assert "Send" not in scope                                 # reading and drafts never ask for it
    box = ms.Outlook({"client_id": "cid"}, lambda: "R1", lambda t: None, http=Graph())
    with pytest.raises(ms.Refused, match="only saves drafts"):
        box._write("POST", ms.GRAPH + "/me/messages/X/send", {})


def test_only_the_owner_sees_and_sends_their_draft(svc):
    key = saved(svc)
    assert svc.drafts_list("robin")["drafts"] == []
    for call in (lambda: svc.draft_view("robin", key), lambda: svc.draft_send("robin", key, "v", True),
                 lambda: svc.draft_discard("robin", key), lambda: svc.draft_edit("robin", key, "v", "s", "t"),
                 lambda: svc.draft_undo("robin", key)):
        with pytest.raises(ms.Refused) as e:
            call()
        assert e.value.code == "gone"
    assert not svc.waits and "DRAFT1" in svc.http.drafts


# ── what is shown is what is sent ───────────────────────────────────────────────────────────────

def test_view_then_send_after_the_undo_wait(svc):
    key = saved(svc)
    view = svc.draft_view("alex", key)
    assert view["inbox"] == "alex@hotmail.example" and view["subject"] == "RE: Giving notice"
    assert view["replying_to"]["address"] == "clerk@council.example" and view["outside"] == [] and view["can_send"]
    out = svc.draft_send("alex", key, view["version"])
    assert {k: out[k] for k in ("state", "undo_s")} == {"state": "waiting", "undo_s": ms.UNDO_S} and out["due"] > 0
    assert not svc.http.sent                                          # nothing yet: the Undo wait
    assert svc.drafts_list("alex")["drafts"][0]["state"] == "waiting"
    with pytest.raises(ms.Refused, match="already being sent"):
        svc.draft_send("alex", key, view["version"])
    run_wait(svc)
    assert [d["id"] for d in svc.http.sent] == ["DRAFT1"] and svc.http.sent[0]["text"].startswith("Yes, I will")
    listed = svc.drafts_list("alex")["drafts"][0]
    assert listed["state"] == "sent" and listed["sent"]
    with pytest.raises(ms.Refused):
        svc.draft_send("alex", key, view["version"])                  # once


def test_undo_stops_it(svc):
    key = saved(svc)
    view = svc.draft_view("alex", key)
    svc.draft_send("alex", key, view["version"])
    assert svc.draft_undo("alex", key) == {"state": "saved"}
    run_wait(svc)                                                     # the timer still fires: nothing is sent
    assert not svc.http.sent and "DRAFT1" in svc.http.drafts
    assert svc.drafts_list("alex")["drafts"][0]["state"] == "saved"
    with pytest.raises(ms.Refused, match="not being sent"):
        svc.draft_undo("alex", key)


def test_a_draft_changed_since_it_was_shown_is_not_sent(svc):
    key = saved(svc)
    view = svc.draft_view("alex", key)
    svc.http.drafts["DRAFT1"]["text"] = "Something else entirely"     # changed in the mail app meanwhile
    with pytest.raises(ms.Refused) as e:
        svc.draft_send("alex", key, view["version"])
    assert e.value.code == "changed" and not svc.waits
    again = svc.draft_view("alex", key)
    assert again["version"] != view["version"] and again["text"] == "Something else entirely"
    with pytest.raises(ms.Refused):
        svc.draft_send("alex", key, "")                               # no version: never


def test_a_draft_changed_during_the_wait_is_not_sent(svc):
    key = saved(svc)
    svc.draft_send("alex", key, svc.draft_view("alex", key)["version"])
    svc.http.drafts["DRAFT1"]["to"] = ["someone@else.example"]
    run_wait(svc)
    assert not svc.http.sent and "DRAFT1" in svc.http.drafts
    listed = svc.drafts_list("alex")["drafts"][0]
    assert listed["state"] == "failed" and "changed while it waited" in listed["why"]


def test_someone_outside_the_conversation_needs_a_second_yes(svc):
    key = saved(svc)
    svc.http.drafts["DRAFT1"]["cc"] = ["stranger@elsewhere.example"]
    view = svc.draft_view("alex", key)
    assert view["outside"] == ["stranger@elsewhere.example"]
    with pytest.raises(ms.Refused) as e:
        svc.draft_send("alex", key, view["version"])
    assert e.value.code == "confirm_outside" and e.value.more["outside"] == ["stranger@elsewhere.example"]
    assert not svc.waits
    for not_yes in ("true", 1, "yes"):                                # only a real yes
        with pytest.raises(ms.Refused):
            svc.draft_send("alex", key, view["version"], not_yes)
    assert svc.draft_send("alex", key, view["version"], True)["state"] == "waiting"


def test_edit_changes_subject_and_text_only_with_the_version_shown(svc):
    key = saved(svc)
    view = svc.draft_view("alex", key)
    with pytest.raises(ms.Refused) as e:
        svc.draft_edit("alex", key, "old", "S", "T")
    assert e.value.code == "changed"
    new = svc.draft_edit("alex", key, view["version"], "Re: Notice", "Both passports, yes.")
    assert (new["subject"], new["text"]) == ("Re: Notice", "Both passports, yes.") and new["version"] != view["version"]
    assert new["to"] == view["to"]                                    # recipients stay unless given
    with pytest.raises(ms.Refused, match="no text"):
        svc.draft_edit("alex", key, new["version"], "S", "  ")
    with pytest.raises(ms.Refused, match="too long"):
        svc.draft_edit("alex", key, new["version"], "S", "x" * (ms.DRAFT_MAX + 1))


def test_the_person_changes_who_it_goes_to_and_is_still_asked_about_someone_new(svc):
    key = saved(svc)
    view = svc.draft_view("alex", key)
    with pytest.raises(ms.Refused, match="not an email address"):
        svc.draft_edit("alex", key, view["version"], "S", "T", "the council", "")
    with pytest.raises(ms.Refused, match="Say who it goes to"):
        svc.draft_edit("alex", key, view["version"], "S", "T", "", "")
    new = svc.draft_edit("alex", key, view["version"], "Re: Notice", "Yes.", "clerk@council.example, Sam <sam@new.example>", "pat@new.example")
    assert new["to"] == ["clerk@council.example", "sam@new.example"] and new["cc"] == ["pat@new.example"]
    assert new["outside"] == ["sam@new.example", "pat@new.example"]        # not in the conversation: asked once more
    with pytest.raises(ms.Refused) as e:
        svc.draft_send("alex", key, new["version"])
    assert e.value.code == "confirm_outside" and not svc.http.sent


def test_the_person_writes_a_reply_and_a_new_email_themselves(svc):
    key = svc.draft_write("alex", f"{G}:o:2", "Both, yes.\nAlex")["key"]
    view = svc.draft_view("alex", key)
    assert view["to"] == ["clerk@council.example"] and view["new_email"] is False and view["replying_to"]["subject"] == "Giving notice"
    assert svc.conversation("alex", f"{G}:o:2")["draft"] == key
    new = svc.draft_write("alex", "", "Good afternoon.", subject="Bins", to="clerk@council.example", cc="sam@new.example")["key"]
    v = svc.draft_view("alex", new)
    assert v["new_email"] and v["to"] == ["clerk@council.example"] and v["cc"] == ["sam@new.example"] and v["text"] == "Good afternoon."
    assert v["outside"] == ["sam@new.example"]
    assert {d["key"]: d["agent"] for d in svc.drafts_list("alex")["drafts"]} == {key: "", new: ""}
    assert not svc.http.sent                                             # written, never sent
    for kw, words in (({"text": " "}, "no text"), ({"text": "x", "to": "a@b.example"}, "needs a subject"),
                      ({"text": "x", "subject": "S"}, "Say who"), ({"text": "x", "id": f"{B}:g:inbox:21"}, "no longer in")):
        with pytest.raises(ms.Refused, match=words):
            svc.draft_write("alex", kw.get("id", ""), kw["text"], subject=kw.get("subject", ""), to=kw.get("to", ""))
    svc.mailboxes[G]["write"] = False
    with pytest.raises(ms.Refused, match="reading only"):
        svc.draft_write("alex", f"{G}:o:2", "x")


def test_the_persons_search_and_unread(svc):
    svc.store.put([{**row("o:30", thread="t30", frm="sam@example.org", subject="Skiing in March", body="Shall we book the chalet?",
                          to="alex@hotmail.example", hours=2), "person": "alex", "box": G, "unread": True}])
    found = svc.search("alex", "chalet")["conversations"]
    assert [c["id"] for c in found] == [f"{G}:o:30"] and found[0]["snippet"].startswith("Shall we book")
    assert svc.search("robin", "chalet") == {"conversations": []} and svc.search("alex", " ") == {"conversations": []}
    mine = {c["id"]: c["unread"] for c in svc.inbox_view("alex")["conversations"]}
    assert mine[f"{G}:o:30"] is True
    svc.store.execute("UPDATE messages SET unread = 0 WHERE id = 'o:30'")
    assert {c["id"]: c["unread"] for c in svc.inbox_view("alex")["conversations"]}[f"{G}:o:30"] is False


def test_discard_deletes_it_and_a_waiting_one_is_not_sent(svc):
    key = saved(svc)
    svc.draft_send("alex", key, svc.draft_view("alex", key)["version"])
    assert svc.draft_discard("alex", key) == {"state": "discarded"}
    run_wait(svc)
    assert not svc.http.sent and "DRAFT1" not in svc.http.drafts
    assert svc.drafts_list("alex")["drafts"] == []


def test_a_draft_sent_or_deleted_in_the_mail_app_is_gone(svc):
    key = saved(svc)
    del svc.http.drafts["DRAFT1"]
    with pytest.raises(ms.Refused) as e:
        svc.draft_view("alex", key)
    assert e.value.code == "gone" and svc.drafts_list("alex")["drafts"] == []


# ── Outlook without Mail.Send; Gmail by SMTP ────────────────────────────────────────────────────

def test_outlook_without_mail_send_says_reconnect_and_keeps_the_draft(tmp_path):
    s = make(tmp_path, grant=("Mail.Read", "Mail.ReadWrite"), scope="Mail.Read Mail.ReadWrite")
    key = saved(s)
    view = s.draft_view("alex", key)
    assert view["can_send"] is False
    with pytest.raises(ms.Refused) as e:
        s.draft_send("alex", key, view["version"])
    assert e.value.code == "reconnect" and not s.waits and "DRAFT1" in s.http.drafts
    # A login file that claims the scope Microsoft never gave: the token is refused, the draft kept.
    s.mailboxes[G]["send"] = True
    s.draft_send("alex", key, view["version"])
    run_wait(s)
    assert not s.http.sent and "DRAFT1" in s.http.drafts
    assert s.drafts_list("alex")["drafts"][0]["state"] == "failed"
    assert not any(u.endswith("/send") for _, u, _, _ in s.http.calls)


def test_gmail_sends_the_threaded_draft_by_smtp_and_removes_it(svc):
    key = saved(svc, "robin", f"{B}:g:inbox:21", "Oui, avec plaisir.\n\nRobin")
    view = svc.draft_view("robin", key)
    assert view["to"] == ["lea@example.fr"] and view["text"].startswith("Oui, avec plaisir.") and view["kind"] == "gmail"
    assert len(svc.imap.drafts) == 1
    svc.draft_send("robin", key, view["version"])
    assert not svc.smtp.sent
    run_wait(svc)
    (frm, to, msg), = svc.smtp.sent
    assert frm == "robin@gmail.example" and to == ["lea@example.fr"] and svc.smtp.logins == ["robin@gmail.example"]
    assert msg["In-Reply-To"] == "<abc@example.fr>" and "<older@example.fr>" in msg["References"]
    assert msg["X-Logos-Draft"] is None and msg["Bcc"] is None and msg["Subject"] == "Re: Repas"
    assert svc.imap.drafts == {}                                      # out of Drafts (Gmail keeps the sent copy)
    assert svc.drafts_list("robin")["drafts"][0]["state"] == "sent"


def test_gmail_edit_keeps_the_thread_and_one_copy(svc):
    key = saved(svc, "robin", f"{B}:g:inbox:21", "Oui.")
    view = svc.draft_view("robin", key)
    new = svc.draft_edit("robin", key, view["version"], "Re: Repas", "Oui, samedi.")
    assert new["text"] == "Oui, samedi." and len(svc.imap.drafts) == 1
    raw = next(iter(svc.imap.drafts.values()))
    assert email.message_from_bytes(raw)["In-Reply-To"] == "<abc@example.fr>"
    svc.draft_discard("robin", key)
    assert svc.imap.drafts == {}


def test_a_failed_send_keeps_the_draft_and_says_why(tmp_path):
    s = make(tmp_path, smtp=Smtp(fail=OSError("no route")))
    key = saved(s, "robin", f"{B}:g:inbox:21", "Oui.")
    view = s.draft_view("robin", key)
    s.draft_send("robin", key, view["version"])
    run_wait(s)
    assert len(s.imap.drafts) == 1 and not any(c[0] in ("STORE", "EXPUNGE") for c in s.imap.log)
    listed = s.drafts_list("robin")["drafts"][0]
    assert listed["state"] == "failed" and "still in your Drafts" in listed["why"]
    s.smtp.fail = None                                                # and it can be sent again
    s.draft_send("robin", key, s.draft_view("robin", key)["version"])
    run_wait(s)
    assert len(s.smtp.sent) == 1 and s.imap.drafts == {}


def test_a_restart_during_the_wait_takes_it_up_again(tmp_path):
    """4 Dec: the wait is minutes, so a restart must not drop a Send its person believes is on its way."""
    s = make(tmp_path)
    key = saved(s)
    s.draft_send("alex", key, s.draft_view("alex", key)["version"], wait=600)
    again = make(tmp_path, graph=s.http)                              # the service starts again on the same state
    listed = again.drafts_list("alex")["drafts"][0]
    assert listed["state"] == "waiting" and listed["due"] and len(again.waits) == 1
    seconds, work = again.waits.pop(0)
    assert 590 < seconds <= 600                                       # the rest of the wait, not a new one
    work()
    assert len(s.http.sent) == 1 and again.drafts_list("alex")["drafts"][0]["state"] == "sent"


def test_a_wait_that_ran_out_while_logos_was_down_is_not_sent_late(tmp_path):
    s = make(tmp_path)
    key = saved(s)
    s.draft_send("alex", key, s.draft_view("alex", key)["version"], wait=10)
    s.store.execute("UPDATE drafts SET due = ? WHERE key = ?", (time.time() - 60, key))     # down past its time
    again = make(tmp_path, graph=s.http)
    listed = again.drafts_list("alex")["drafts"][0]
    assert listed["state"] == "failed" and "restarted while it was waiting" in listed["why"] and not again.waits
    assert not s.http.sent
    again.draft_send("alex", key, again.draft_view("alex", key)["version"], wait=0)         # its person sends it again
    again.waits.pop(0)[1]()
    assert len(s.http.sent) == 1


def test_a_draft_changed_while_logos_was_down_is_not_sent(tmp_path):
    s = make(tmp_path)
    key = saved(s)
    s.draft_send("alex", key, s.draft_view("alex", key)["version"], wait=600)
    again = make(tmp_path, graph=s.http)
    ref = again.store.query("SELECT ref FROM drafts WHERE key = ?", (key,))[0]["ref"]
    again.mailboxes[G]["client"].edit_draft(ref, "Re: Giving notice", "Something else entirely.")   # changed in the mail app
    again.waits.pop(0)[1]()
    listed = again.drafts_list("alex")["drafts"][0]
    assert listed["state"] == "failed" and "changed while it waited" in listed["why"] and not s.http.sent


def test_the_wait_is_the_persons_choice_within_bounds(svc):
    assert [ms.wait_seconds(v) for v in (0, 10, 300, 3600, "30")] == [0, 10, 300, 3600, 30]
    assert [ms.wait_seconds(v) for v in (None, -1, 3601, "soon", True, 1e9)] == [ms.UNDO_S] * 6
    key = saved(svc)
    out = svc.draft_send("alex", key, svc.draft_view("alex", key)["version"], wait=30)
    assert out["undo_s"] == 30 and svc.waits[0][0] == 30
    assert svc.drafts_list("alex")["drafts"][0]["due"] == pytest.approx(out["due"])


def test_send_now_skips_the_rest_of_the_wait_and_an_old_timer_sends_nothing(svc):
    key = saved(svc)
    svc.draft_send("alex", key, svc.draft_view("alex", key)["version"], wait=600)
    assert svc.draft_send_now("alex", key)["state"] == "waiting"
    (first_s, first), (now_s, now_work) = svc.waits
    assert (first_s, now_s) == (600, 0)
    now_work()
    assert len(svc.http.sent) == 1
    first()                                                            # the ten-minute timer, later: nothing more
    assert len(svc.http.sent) == 1
    with pytest.raises(ms.Refused):
        svc.draft_send_now("alex", key)                                # already sent


def test_undo_then_send_again_is_not_sent_by_the_first_timer(svc):
    key = saved(svc)
    v = svc.draft_view("alex", key)["version"]
    svc.draft_send("alex", key, v, wait=10)
    svc.draft_undo("alex", key)
    svc.draft_send("alex", key, v, wait=600)
    svc.waits[0][1]()                                                  # the first Send's timer fires at its own time
    assert not svc.http.sent and svc.drafts_list("alex")["drafts"][0]["state"] == "waiting"
    svc.waits[1][1]()
    assert len(svc.http.sent) == 1


def test_changing_a_draft_that_waits_cancels_the_send(svc):
    key = saved(svc)
    v = svc.draft_view("alex", key)["version"]
    svc.draft_send("alex", key, v, wait=600)
    out = svc.draft_edit("alex", key, v, "Re: Giving notice", "I will bring one.")
    assert out["cancelled_send"] is True and out["state"] == "saved"
    svc.waits[0][1]()
    assert not svc.http.sent


def test_the_list_says_who_the_reply_answers_and_which_agent_saved_it(svc):
    saved(svc)
    row_ = svc.drafts_list("alex")["drafts"][0]
    assert row_["agent"] == "alex" and "@" not in row_["reply_from"]


# ── what the agent learns ───────────────────────────────────────────────────────────────────────

def test_the_agent_is_told_the_outcome_and_nothing_else(svc):
    key = saved(svc)
    assert "waiting in your person's Drafts" in svc.mail_thread("alex", f"{G}:o:2")["your_draft"]
    view = svc.draft_view("alex", key)
    svc.draft_edit("alex", key, view["version"], "A new subject", "Private words the agent never wrote.")
    svc.draft_send("alex", key, svc.draft_view("alex", key)["version"])
    run_wait(svc)
    note = svc.mail_thread("alex", f"{G}:o:2")["your_draft"]
    assert "Your person sent the reply you drafted" in note
    assert "Private words" not in note and "A new subject" not in note and "clerk@" not in note
    key2 = saved(svc)
    svc.draft_discard("alex", key2)
    assert "discarded" in svc.mail_thread("alex", f"{G}:o:2")["your_draft"]
    assert "your_draft" not in svc.mail_thread("robin", f"{B}:g:inbox:21")


def test_build_reads_people_and_the_send_scope(tmp_path):
    cfg = {"agents": {"alex": {"token": "t", "person": "alex"}}, "people": {"alex": ALEX},
           "mailboxes": {G: {"kind": "outlook", "person": "alex", "address": "a@hotmail.example", "client_id": "c",
                             "refresh_token": "r", "scope": "Mail.Read Mail.ReadWrite"},
                         "aaaa0002": {"kind": "outlook", "person": "alex", "address": "b@hotmail.example",
                                      "client_id": "c", "refresh_token": "r",
                                      "scope": "https://graph.microsoft.com/Mail.ReadWrite https://graph.microsoft.com/Mail.Send"},
                         B: {"kind": "gmail", "person": "alex", "address": "g@gmail.example", "app_password": "x"}}}
    s = ms.build(cfg, str(tmp_path))
    assert [s.mailboxes[b]["send"] for b in (G, "aaaa0002", B)] == [False, True, True]
    assert s.person_for_token(ALEX) == "alex" and s.person_for_token("t") is None
    assert ms.build({**cfg, "people": {}}, str(tmp_path)).person_for_token(ALEX) is None


def test_version_is_what_it_says_and_to_whom():
    a = {"to": ["A@x.example"], "cc": [], "bcc": [], "subject": "Hi", "text": "One\r\nTwo  \n"}
    assert ms.draft_version(a) == ms.draft_version({**a, "to": ["a@x.example"], "text": "One\nTwo"})
    for change in ({"to": ["b@x.example"]}, {"cc": ["c@x.example"]}, {"bcc": ["c@x.example"]}, {"subject": "Ho"},
                   {"text": "One\nTwo!"}):
        assert ms.draft_version({**a, **change}) != ms.draft_version(a)


def test_after_the_provider_refuses_a_send_the_next_drafts_go_from_the_mail_app(svc):
    """10 Dec: Microsoft's outgoing filter refused every email Logos sent from a Hotmail inbox; the mail app's went."""
    key = saved(svc)
    svc.draft_send("alex", key, svc.draft_view("alex", key)["version"])
    run_wait(svc)
    assert not svc.send_refused(G)                                    # sent, and nothing came back
    svc.store.put([{**row("o:77", thread="registry", frm="postmaster@outlook.example", subject="Undeliverable: RE: Giving notice",
                          body="Delivery has failed.\nRemote server returned '554 5.7.0 '", hours=0, automated=True),
                    # dated as it arrives: the helpers' clock is the moment this file was read, which in a whole run is
                    # minutes before this test sends, and only what comes back around the send counts
                    "date": ms.iso(ms.now()), "person": "alex", "box": G}])
    assert svc.send_refused(G)
    saved(svc, body="Second try.")                                    # a new draft for the same email
    key2 = svc.store.query("SELECT key FROM drafts WHERE state = 'saved'", ())[0]["key"]
    view = svc.draft_view("alex", key2)
    assert view["can_send"] and view["send_in_app"] is True
    with pytest.raises(ms.Refused, match="mail app") as e:
        svc.draft_send("alex", key2, view["version"])
    assert e.value.code == "in_app"
    assert svc.drafts_list("alex")["send_off"] == [svc.address(G)]    # Settings says so, with Try again
    with pytest.raises(ms.Refused):
        svc.send_retry("alex", "someone-else@example.org")           # only a mailbox of their own
    svc.send_retry("alex", svc.address(G))                            # the person's own say: tried from Logos again
    assert not svc.send_refused(G) and svc.drafts_list("alex")["send_off"] == []
    assert "send_in_app" not in svc.draft_view("alex", key2)
    assert svc.draft_send("alex", key2, view["version"])["state"] == "waiting"
    svc.meta(G, "send_retry", "2000-01-01T00:00:00Z")                 # (as before the retry, for the check below)
    assert svc.send_refused(G)
    # a wrong address coming back is not the provider refusing Logos
    svc.store.execute("UPDATE messages SET body = ? WHERE id = 'o:77'", ("The address was not found. 550 5.1.1",))
    assert not svc.send_refused(G)


def test_as_shipped_no_mailbox_sends_from_logos(svc, monkeypatch):
    """11 Dec (the owner: no Send for any mailbox, "we just have Open Outlook", "same with Gmail"): every draft is marked
    for the mail app, a send is refused with the words that say where the draft is, and Settings has nothing to retry."""
    monkeypatch.setattr(ms, "SEND_FROM_LOGOS", False)
    key = saved(svc)
    view = svc.draft_view("alex", key)
    assert view["send_in_app"] is True and svc.send_refused(G)
    with pytest.raises(ms.Refused):
        svc.draft_send("alex", key, view["version"])
    assert svc.drafts_list("alex")["send_off"] == []
    assert svc.store.query("SELECT state FROM drafts WHERE key = ?", (key,))[0]["state"] == "saved"
