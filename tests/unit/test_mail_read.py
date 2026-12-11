"""11 Dec: the Email page's Mark as read and Refresh (gateway/mail_service.py read_set, refresh, _follow_read).
Marking read is the person's own act, from their own screen: it marks the emails read in the mailbox too, and no
agent tool does it. The copy also follows what was read in the mail app (it kept the unread it was copied with)."""
import json

import pytest

from tests.unit.test_mail_drafts import ms, G, B
from tests.unit.test_mail_service import FakeBox, row


class Box(FakeBox):
    """A mailbox that can be marked read, and says which Inbox emails are unread."""

    def __init__(self, inbox=(), sent=(), unread=None):
        super().__init__(inbox, sent)
        self.marked, self.unread, self.fail = [], unread, False

    def mark_read(self, ids):
        if self.fail:
            raise ms.Refused("Gmail did not mark it read.")
        self.marked.append(list(ids))

    def unread_ids(self, since):
        return self.unread


@pytest.fixture
def svc(tmp_path):
    store = ms.Store(str(tmp_path / "mail.db"))
    alex = Box(inbox=[row("g:inbox:1", thread="t", frm="sam@example.org", hours=30),
                      row("g:inbox:2", thread="t", frm="sam@example.org", hours=2),
                      row("g:inbox:3", thread="other", frm="kim@example.org", hours=1)])
    robin = Box(inbox=[row("g:inbox:7", thread="r", frm="lea@example.fr", to="robin@gmail.example")])
    s = ms.Service(store, {"alex": {"token": "ta", "person": "alex"}, "robin": {"token": "tr", "person": "robin"}},
                   {G: {"client": alex, "person": "alex", "kind": "gmail", "address": "alex@gmail.example", "exclude": []},
                    B: {"client": robin, "person": "robin", "kind": "gmail", "address": "robin@gmail.example", "exclude": []}},
                   log=lambda m: None)
    s.sync(G); s.sync(B)
    s.alex, s.robin = alex, robin
    return s


def unread(svc, person="alex"):
    return {c["id"]: c["unread"] for c in svc.inbox_view(person)["conversations"]}


def test_marking_a_conversation_read_marks_its_emails_in_the_mailbox_too(svc):
    assert unread(svc) == {f"{G}:g:inbox:2": True, f"{G}:g:inbox:3": True}
    assert svc.read_set("alex", f"{G}:g:inbox:2") == {"ok": True, "read": 2}          # both unread emails of it
    assert svc.alex.marked == [["g:inbox:1", "g:inbox:2"]]
    assert unread(svc) == {f"{G}:g:inbox:2": False, f"{G}:g:inbox:3": True}
    assert svc.read_set("alex", f"{G}:g:inbox:2") == {"ok": True, "read": 0} and len(svc.alex.marked) == 1   # nothing left


def test_only_your_own_email_and_a_refusal_leaves_it_unread(svc):
    for who, mid in (("alex", f"{B}:g:inbox:7"), ("alex", f"{G}:nothing"), ("alex", "")):
        with pytest.raises(ms.Refused):
            svc.read_set(who, mid)
    assert svc.robin.marked == []
    svc.alex.fail = True
    with pytest.raises(ms.Refused):
        svc.read_set("alex", f"{G}:g:inbox:3")
    assert unread(svc)[f"{G}:g:inbox:3"] is True                                       # the mailbox said no: not read here either


def test_no_agent_tool_marks_read():
    assert not any("read_set" in t["name"] or "mark" in t["name"] for t in ms.TOOLS)
    assert "mail_mark_read" not in ms.TOOL_NAMES


def test_refresh_copies_the_persons_own_mailboxes_now_and_follows_what_was_read(svc):
    svc.alex.rows["inbox"].append(row("g:inbox:4", thread="new", frm="new@example.org", hours=0))
    svc.alex.unread = {"g:inbox:3", "g:inbox:4"}                                       # 1 and 2 were read in the mail app
    before = len(svc.robin.calls)
    assert svc.refresh("alex") == {"ok": True, "refreshed": 1, "failed": []}
    assert len(svc.robin.calls) == before                                              # nobody else's mailbox
    assert unread(svc) == {f"{G}:g:inbox:4": True, f"{G}:g:inbox:3": True, f"{G}:g:inbox:2": False}
    svc.alex.unread = None                                                             # could not be asked: nothing changes
    svc.refresh("alex")
    assert unread(svc)[f"{G}:g:inbox:3"] is True

    def broken(folder, since, known=(), until=None):
        raise OSError("no network")
    svc.alex.fetch = broken
    assert svc.refresh("alex") == {"ok": False, "refreshed": 0, "failed": ["alex@gmail.example"]}


class Imap:
    def __init__(self):
        self.did = []

    def login(self, user, pw):
        return "OK", [b""]

    def select(self, box, readonly=False):
        self.did.append(("select", box, readonly)); return "OK", [b"1"]

    def uid(self, cmd, *args):
        self.did.append((cmd,) + args)
        return "OK", [b"5 9"] if cmd == "SEARCH" else [b""]

    def logout(self):
        pass


def test_gmail_sets_seen_on_those_inbox_emails_and_nothing_else():
    imap = Imap()
    g = ms.Gmail({"address": "robin@gmail.example", "app_password": "x"}, connect=lambda: imap)
    g.mark_read(["g:inbox:21", "g:inbox:22", "g:sent:3", "o:x"])
    assert imap.did == [("select", "INBOX", False), ("STORE", "21,22", "+FLAGS", "(\\Seen)")]
    imap.did.clear()
    assert g.unread_ids(ms.now()) == {"g:inbox:5", "g:inbox:9"} and imap.did[0] == ("select", "INBOX", True)


def test_outlook_patches_is_read_only():
    calls = []

    def http(method, url, headers, body=None):
        calls.append((method, url, body))
        if url.endswith("/token"):
            return 200, json.dumps({"access_token": "W", "refresh_token": "R2", "expires_in": 3600}).encode()
        return 200, b"{}"
    o = ms.Outlook({"client_id": "cid"}, lambda: "R1", lambda t: None, http=http)
    o.mark_read(["o:AB/1="])
    graph = [c for c in calls if not c[1].endswith("/token")]
    assert [(m, u.split("/me/")[1], json.loads(b)) for m, u, b in graph] == [("PATCH", "messages/AB%2F1%3D", {"isRead": True})]


def test_outlook_reads_every_page_of_unread_or_none():
    """11 Dec: with more than 200 unread, the first page alone was taken for all of them, and the newer unread
    emails were shown as read."""
    pages = {"1": {"value": [{"id": "a"}, {"id": "b"}], "@odata.nextLink": "https://graph.microsoft.com/v1.0/next2"},
             "2": {"value": [{"id": "c"}]}}

    def http(method, url, headers, body=None):
        if url.endswith("/token"):
            return 200, json.dumps({"access_token": "R", "refresh_token": "R2", "expires_in": 3600}).encode()
        return 200, json.dumps(pages["2" if url.endswith("next2") else "1"]).encode()
    o = ms.Outlook({"client_id": "cid"}, lambda: "R1", lambda t: None, http=http)
    assert o.unread_ids(ms.now()) == {"o:a", "o:b", "o:c"}
    pages["2"]["@odata.nextLink"] = "https://graph.microsoft.com/v1.0/next2"            # it never ends: not known
    assert o.unread_ids(ms.now()) is None
    o.http = lambda *a, **k: (500, b"{}")
    assert o.unread_ids(ms.now()) is None
