"""13 Dec: an agent replaces a draft it saved itself (mail_save_draft ``replaces``), and nothing else.

Fake Gmail (IMAP Drafts) and Outlook (Graph): the new draft is saved first; the old one is removed only when the
service's own record says this agent saved it in this mailbox and it still waits, and the mailbox finds it in Drafts
under the same Message-ID / id, unchanged since. Otherwise it stays and the agent is told so. Gmail removes by UID
EXPUNGE of that one UID, never a folder-wide EXPUNGE.
"""
import email
import email.policy
import importlib.util
import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("logos_mail_service_replace", REPO / "gateway" / "mail_service.py")
ms = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = ms
spec.loader.exec_module(ms)

from tests.unit.test_mail_service import row  # noqa: E402

G, O, G2 = "aaaa0001", "bbbb0001", "aaaa0002"


class DraftsIMAP:
    """Gmail over IMAP: an Inbox with one email to answer, and a Drafts folder of uid -> (flags, bytes)."""

    def __init__(self, orig: bytes):
        self.orig, self.drafts, self.next_uid, self.selected = orig, {}, 1, None
        self.log, self.fail_expunge, self.fail_append, self.plain_expunges = [], False, False, 0

    def login(self, user, pw):
        return "OK", [b""]

    def logout(self):
        pass

    def list(self):
        return "OK", [b'(\\HasNoChildren) "/" "INBOX"', b'(\\HasNoChildren \\Drafts) "/" "[Gmail]/Drafts"',
                      b'(\\HasNoChildren \\Sent) "/" "[Gmail]/Sent Mail"']

    def select(self, box, readonly=False):
        self.selected = box
        return "OK", [b"1"]

    def append(self, folder, flags, when, message):
        assert folder == '"[Gmail]/Drafts"'
        if self.fail_append:
            return "NO", [b"over quota"]
        self.drafts[self.next_uid] = ({"\\Draft"}, message)
        self.next_uid += 1
        self.log.append(("APPEND", self.next_uid - 1))
        return "OK", [b"done"]

    def expunge(self):                       # a folder-wide EXPUNGE: must never be used
        self.plain_expunges += 1
        for uid in [u for u, (f, _) in self.drafts.items() if "\\Deleted" in f]:
            del self.drafts[uid]
        return "OK", [b""]

    def uid(self, cmd, *args):
        self.log.append((cmd,) + args)
        if cmd == "FETCH" and "HEADER.FIELDS" in args[1]:
            return "OK", [(b"21 (UID 21 BODY[HEADER.FIELDS ...] {100}", self.orig), b")"]
        assert self.selected == '"[Gmail]/Drafts"'
        if cmd == "SEARCH":
            want = args[-1].strip('"')
            hits = [str(u).encode() for u, (_, raw) in self.drafts.items()
                    if want in str(email.message_from_bytes(raw).get("Message-ID") or "")]
            return "OK", [b" ".join(hits)]
        if cmd == "FETCH":
            uid = int(args[0])
            if uid not in self.drafts:
                return "OK", [None]
            return "OK", [(f"1 (UID {uid} BODY[] {{9}}".encode(), self.drafts[uid][1]), b")"]
        if cmd == "STORE":
            uid = int(args[0])
            assert "," not in args[0] and ":" not in args[0]              # one message, never a range
            flags, _ = self.drafts[uid]
            (flags.add if args[1] == "+FLAGS" else flags.discard)("\\Deleted")
            return "OK", [b""]
        if cmd == "EXPUNGE":
            uid = int(args[0])
            if self.fail_expunge:
                return "NO", [b"no UIDPLUS"]
            assert "\\Deleted" in self.drafts[uid][0]
            del self.drafts[uid]
            return "OK", [b""]
        raise AssertionError(cmd)

    def edit(self, uid, change):
        flags, raw = self.drafts[uid]
        self.drafts[uid] = (flags, change(raw))


class Graph:
    """Outlook: Graph messages id -> fields; the Drafts folder is DRAFTS."""

    def __init__(self):
        self.msgs, self.n, self.calls, self.fail_delete = {}, 0, [], False

    def _new(self, **more):
        self.n += 1
        mid = f"M{self.n}="
        self.msgs[mid] = {"id": mid, "isDraft": True, "parentFolderId": "DRAFTS", "changeKey": f"ck{self.n}",
                          "subject": more.get("subject", "RE: Notice"), "webLink": "https://outlook.example/x",
                          "toRecipients": [{"emailAddress": {"address": "clerk@council.example"}}]}
        return self.msgs[mid]

    def __call__(self, method, url, headers, body=None):
        self.calls.append((method, url))
        if url.endswith("/token"):
            return 200, json.dumps({"access_token": "T", "expires_in": 3600}).encode()
        path = url.split("/v1.0", 1)[-1].split("?", 1)[0]
        if path == "/me/mailFolders/drafts":
            return 200, json.dumps({"id": "DRAFTS"}).encode()
        if method == "POST" and path.endswith("/createReply"):
            return 201, json.dumps(self._new()).encode()
        if method == "POST" and path == "/me/messages":
            sent = json.loads(body)
            return 201, json.dumps(self._new(subject=sent["subject"])).encode()
        mid = __import__("urllib.parse").parse.unquote(path.rsplit("/", 1)[-1])
        if mid not in self.msgs:
            return 404, b"{}"
        if method == "PATCH":
            m = self.msgs[mid]
            m["changeKey"] = m["changeKey"] + "p"
            m.update({k: v for k, v in json.loads(body).items() if k == "subject"})
            return 200, json.dumps(m).encode()
        if method == "GET":
            return 200, json.dumps(self.msgs[mid]).encode()
        if method == "DELETE":
            if self.fail_delete:
                return 500, b"{}"
            del self.msgs[mid]
            return 204, b""
        return 400, b"{}"


def original() -> bytes:
    m = email.message.EmailMessage()
    m["From"] = "Lea <lea@example.fr>"; m["To"] = "robin@gmail.example"
    m["Subject"] = "Samedi"; m["Message-ID"] = "<abc@example.fr>"
    m.set_content("x")
    return m.as_bytes()


@pytest.fixture
def svc(tmp_path):
    store = ms.Store(str(tmp_path / "mail.db"))
    imap, graph = DraftsIMAP(original()), Graph()
    gmail = ms.Gmail({"address": "robin@gmail.example", "app_password": "x"}, connect=lambda: imap)
    gmail2 = ms.Gmail({"address": "robin@work.example", "app_password": "x"}, connect=lambda: imap)
    outlook = ms.Outlook({"client_id": "cid"}, lambda: "R1", lambda t: None, http=graph)
    s = ms.Service(store, {"robin": {"token": "t1", "person": "robin"}, "helper": {"token": "t2", "person": "robin"},
                           "alex": {"token": "t3", "person": "alex"}},
                   {G: {"client": gmail, "person": "robin", "kind": "gmail", "address": "robin@gmail.example",
                        "exclude": [], "drafts": True, "write": True},
                    G2: {"client": gmail2, "person": "robin", "kind": "gmail", "address": "robin@work.example",
                         "exclude": [], "drafts": True, "write": True},
                    O: {"client": outlook, "person": "alex", "kind": "outlook", "address": "alex@hotmail.example",
                        "exclude": [], "drafts": True, "write": True}},
                   log=lambda m: None, people={"robin": "p" * 40})
    store.put([{**row("g:inbox:21", thread="99", frm="lea@example.fr", subject="Samedi", to="robin@gmail.example"),
                "person": "robin", "box": G},
               {**row("o:2", thread="t", frm="clerk@council.example", subject="Notice"), "person": "alex", "box": O}])
    s.imap, s.graph = imap, graph
    return s


def new(svc, body, agent="robin", inbox="robin@gmail.example", **kw):
    return svc.mail_save_draft(agent, "", body, subject="Samedi", to="lea@example.fr", inbox=inbox, **kw)


def texts(svc):
    return sorted(email.message_from_bytes(raw, policy=email.policy.default).get_content().strip()
                  for _f, raw in svc.imap.drafts.values())


def state(svc, key):
    return svc.store.query("SELECT state FROM drafts WHERE key = ?", (key,))[0]["state"]


# ── Gmail ──

def test_gmail_replaces_its_own_unchanged_draft_after_saving_the_new_one(svc):
    first = new(svc, "Oui pour samedi.")
    assert first["draft"] and "replaced" not in first
    second = new(svc, "Oui pour samedi, 19h.", replaces=first["draft"])
    assert second["saved"] and second["replaced"] is True and "one draft" in second["note"]
    assert texts(svc) == ["Oui pour samedi, 19h."]
    order = [c[0] for c in svc.imap.log]
    assert order.index("APPEND", 1) < order.index("STORE") < order.index("EXPUNGE")      # saved first, then removed
    expunge = next(c for c in svc.imap.log if c[0] == "EXPUNGE")
    assert expunge == ("EXPUNGE", "1") and svc.imap.plain_expunges == 0                 # that one UID only
    assert state(svc, first["draft"]) == "replaced"
    keys = [d["key"] for d in svc.drafts_list("robin")["drafts"]]
    assert keys == [second["draft"]]                                                       # Drafts to send drops it
    with pytest.raises(ms.Refused, match="replaced"):
        svc.draft_view("robin", first["draft"])


def test_a_reply_replaces_too_and_mail_thread_gives_the_id(svc):
    first = svc.mail_save_draft("robin", f"{G}:g:inbox:21", "Oui.")
    note = svc.mail_thread("robin", f"{G}:g:inbox:21")["your_draft"]
    assert first["draft"] in note and "replaces" in note
    second = svc.mail_save_draft("robin", f"{G}:g:inbox:21", "Oui, 19h.", replaces=first["draft"])
    assert second["replaced"] is True and texts(svc) == ["Oui, 19h."]
    assert second["draft"] in svc.mail_thread("robin", f"{G}:g:inbox:21")["your_draft"]


def test_kept_when_the_person_edited_it(svc):
    first = new(svc, "Oui pour samedi.")
    svc.imap.edit(1, lambda raw: raw.replace(b"Oui pour samedi.", b"Oui pour dimanche."))
    second = new(svc, "Oui, 19h.", replaces=first["draft"])
    assert second["saved"] and second["replaced"] is False
    assert "changed it" in second["note"] and "stays in their Drafts" in second["note"]
    assert texts(svc) == ["Oui pour dimanche.", "Oui, 19h."]
    assert not [c for c in svc.imap.log if c[0] in ("STORE", "EXPUNGE")]
    assert state(svc, first["draft"]) == "saved"


def test_kept_when_it_left_drafts_or_lost_its_mark(svc):
    first = new(svc, "Un.")
    svc.imap.drafts.clear()                                  # sent or deleted from the mail app
    out = new(svc, "Deux.", replaces=first["draft"])
    assert out["replaced"] is False and "no longer in Drafts" in out["note"]
    second = out
    svc.imap.edit(2, lambda raw: raw.replace(b"X-Logos-Draft: 1", b"X-Other: 1"))
    out = new(svc, "Trois.", replaces=second["draft"])
    assert out["replaced"] is False and "not the one Logos saved" in out["note"]
    assert len(svc.imap.drafts) == 2 and svc.imap.plain_expunges == 0


def test_kept_when_another_agents_or_the_persons_own_or_another_mailbox(svc):
    theirs = new(svc, "De l'autre agent.", agent="helper")
    out = new(svc, "Le mien.", replaces=theirs["draft"])
    assert out["replaced"] is False and "not a draft you saved" in out["note"]
    own = svc.draft_write("robin", "", "Écrit par moi.", subject="Moi", to="lea@example.fr", inbox="robin@gmail.example")
    out = new(svc, "Encore.", replaces=own["key"])                       # the person's own draft
    assert out["replaced"] is False and "not a draft you saved" in out["note"]
    work = new(svc, "Au travail.", inbox="robin@work.example")
    out = new(svc, "Ici.", replaces=work["draft"])
    assert out["replaced"] is False and "another inbox" in out["note"]
    alex = svc.mail_save_draft("alex", f"{O}:o:2", "Yes.")
    out = new(svc, "Là.", replaces=alex["draft"])
    assert out["replaced"] is False and "not a draft you saved" in out["note"]
    assert "Yes." not in texts(svc) and not [c for c in svc.imap.log if c[0] in ("STORE", "EXPUNGE")]
    assert "M1=" in svc.graph.msgs


def test_kept_when_its_person_took_it_up(svc):
    first = new(svc, "Un.")
    svc._set(first["draft"], state="discarded")
    out = new(svc, "Deux.", replaces=first["draft"])
    assert out["replaced"] is False and "discarded" in out["note"]


def test_a_failed_expunge_leaves_both_and_takes_the_flag_off(svc):
    first = new(svc, "Un.")
    svc.imap.fail_expunge = True
    out = new(svc, "Deux.", replaces=first["draft"])
    assert out["saved"] and out["replaced"] is False and "did not remove it" in out["note"]
    assert texts(svc) == ["Deux.", "Un."] and all("\\Deleted" not in f for f, _ in svc.imap.drafts.values())
    assert svc.imap.plain_expunges == 0 and state(svc, first["draft"]) == "saved"


def test_a_failed_save_touches_nothing(svc):
    first = new(svc, "Un.")
    svc.imap.fail_append = True
    with pytest.raises(ms.Refused):
        new(svc, "Deux.", replaces=first["draft"])
    assert texts(svc) == ["Un."] and state(svc, first["draft"]) == "saved"


# ── Outlook ──

def test_outlook_replaces_its_own_unchanged_draft(svc):
    first = svc.mail_save_draft("alex", f"{O}:o:2", "Yes.")
    second = svc.mail_save_draft("alex", f"{O}:o:2", "Yes, Thursday.", replaces=first["draft"])
    assert second["replaced"] is True and list(svc.graph.msgs) == ["M2="]
    deletes = [u for m, u in svc.graph.calls if m == "DELETE"]
    assert len(deletes) == 1 and deletes[0].endswith("/me/messages/M1%3D")
    last_post = max(i for i, (m, u) in enumerate(svc.graph.calls) if m in ("POST", "PATCH") and "/token" not in u)
    assert last_post < [m for m, _ in svc.graph.calls].index("DELETE")                  # the new one first
    assert not any("send" in u.lower() for _m, u in svc.graph.calls if "/me/" in u)


def test_outlook_kept_when_edited_moved_or_sent(svc):
    for spoil, words in ((lambda m: m.update(changeKey="other"), "changed it"),
                         (lambda m: m.update(parentFolderId="ARCHIVE"), "no longer in Drafts"),
                         (lambda m: m.update(isDraft=False), "no longer in Drafts")):
        first = svc.mail_save_draft("alex", f"{O}:o:2", "Yes.")
        spoil(svc.graph.msgs[svc.store.query("SELECT ref FROM drafts WHERE key = ?", (first["draft"],))[0]["ref"]])
        out = svc.mail_save_draft("alex", f"{O}:o:2", "Yes, Thursday.", replaces=first["draft"])
        assert out["replaced"] is False and words in out["note"], words
    assert not [m for m, _ in svc.graph.calls if m == "DELETE"]
    first = svc.mail_save_draft("alex", f"{O}:o:2", "Yes.")
    svc.graph.fail_delete = True
    out = svc.mail_save_draft("alex", f"{O}:o:2", "Again.", replaces=first["draft"])
    assert out["replaced"] is False and state(svc, first["draft"]) == "saved"


def test_over_rpc_and_the_tool_says_so(svc):
    first = new(svc, "Un.")
    r = ms.handle_rpc(svc, "robin", {"id": 1, "method": "tools/call", "params": {"name": "mail_save_draft", "arguments": {
        "to": "lea@example.fr", "subject": "Samedi", "body": "Deux.", "inbox": "robin@gmail.example",
        "replaces": first["draft"]}}})["result"]
    assert not r["isError"] and json.loads(r["content"][0]["text"])["replaced"] is True
    tool = next(t for t in ms.TOOLS if t["name"] == "mail_save_draft")
    assert "replaces" in tool["inputSchema"]["properties"] and "replaces" in tool["description"]
    assert not [t["name"] for t in ms.TOOLS if "delete" in t["name"] or "send" in t["name"] or "move" in t["name"]]


# ── 14 Dec: every save is read back; the agent says only the line the read-back allows ──
# An agent said a draft was in its person's Drafts when nothing had been saved.

def test_gmail_save_is_read_back_and_confirmed(svc):
    out = new(svc, "Oui pour samedi.")
    assert out["verified"] is True and "unconfirmed" not in out
    assert out["confirmation"] == ("I've drafted it. It's in the Drafts folder of robin@gmail.example, not sent: open "
                                   "it in your mail app and send it when you're happy.")
    assert "say the `confirmation` line word for word" in out["note"]
    assert [c[0] for c in svc.imap.log][-2:] == ["SEARCH", "FETCH"]                         # looked for after saving


def test_gmail_not_found_after_saving_is_unconfirmed(svc, monkeypatch):
    monkeypatch.setattr(svc.mailboxes[G]["client"], "read_draft", lambda ref: None)
    out = new(svc, "Oui.")
    assert out["saved"] is True and out["verified"] is False and "confirmation" not in out
    assert out["unconfirmed"] == ("I saved it, but I couldn't confirm it is in the Drafts of robin@gmail.example: "
                                  "please have a look there.")


def test_a_read_back_that_fails_is_unconfirmed_not_an_error(svc, monkeypatch):
    def broken(ref):
        raise OSError("connection reset")
    monkeypatch.setattr(svc.mailboxes[G]["client"], "read_draft", broken)
    out = new(svc, "Oui.")
    assert out["saved"] is True and out["verified"] is False and "couldn't confirm" in out["unconfirmed"]


def test_a_replace_says_updated_or_that_the_old_one_stays(svc):
    first = new(svc, "Un.")
    second = new(svc, "Deux.", replaces=first["draft"])
    assert second["verified"] and second["replaced"] is True
    assert second["confirmation"].startswith("I've updated it. The new version is in the Drafts folder of "
                                             "robin@gmail.example and the earlier one was taken out: one draft, not sent.")
    svc.imap.edit(2, lambda raw: raw.replace(b"Deux.", b"Deux, change."))          # the person edited it
    third = new(svc, "Trois.", replaces=second["draft"])
    assert third["verified"] and third["replaced"] is False and third["kept_because"]
    assert third["confirmation"].startswith("I've drafted the new version. It's in the Drafts folder of "
                                            "robin@gmail.example, not sent, but the earlier one is still there too (")
    assert "updated" not in third["confirmation"]


def test_an_unconfirmed_replace_still_says_what_became_of_the_old_one(svc, monkeypatch):
    first = new(svc, "Un.")
    monkeypatch.setattr(svc.mailboxes[G]["client"], "read_draft", lambda ref: None)
    second = new(svc, "Deux.", replaces=first["draft"])
    assert second["replaced"] is True and second["unconfirmed"].endswith("The earlier version was taken out.")
    third = new(svc, "Trois.", replaces="not-a-draft")
    assert third["replaced"] is False and third["unconfirmed"].endswith("The earlier version is still there too.")


def test_outlook_save_and_replace_are_read_back(svc, monkeypatch):
    first = svc.mail_save_draft("alex", f"{O}:o:2", "Yes.")
    assert first["verified"] is True and "Drafts folder of alex@hotmail.example, not sent" in first["confirmation"]
    second = svc.mail_save_draft("alex", f"{O}:o:2", "Yes, Thursday.", replaces=first["draft"])
    assert second["verified"] is True and second["confirmation"].startswith("I've updated it.")
    assert any(m == "GET" and "/me/messages/M2%3D?$select=subject" in u for m, u in svc.graph.calls)   # read back
    monkeypatch.setattr(svc.mailboxes[O]["client"], "read_draft", lambda ref: None)     # moved or deleted at once
    third = svc.mail_save_draft("alex", f"{O}:o:2", "Yes, Friday.")
    assert third["saved"] is True and third["verified"] is False and "couldn't confirm" in third["unconfirmed"]


def test_the_rules_say_only_the_confirmation_line():
    import pathlib
    soul = " ".join((pathlib.Path(__file__).resolve().parents[2] / "souls/_shared/mail.md").read_text().split())
    assert "say only the `confirmation` line" in soul and "`unconfirmed`" in soul
    assert "No `mail_save_draft` in this answer: never say it is in Drafts" in soul
    tool = next(t for t in ms.TOOLS if t["name"] == "mail_save_draft")
    assert "`confirmation` (or `unconfirmed`)" in tool["description"]
