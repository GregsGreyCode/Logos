"""F40: connecting your own mailbox from Settings › Email (gateway/mail_connect.py)."""
import asyncio
import imaplib

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import mail_connect as mc


def test_files_are_private_and_keep_exclusions(tmp_path):
    env = {"XDG_CONFIG_HOME": str(tmp_path)}
    box = mc.save_box(env, "greg", {"kind": "gmail", "address": "g@x.example", "app_password": "a" * 16,
                                    "exclude": ["bank.example"]})
    p = tmp_path / "logos" / "mail" / "greg" / f"{box['id']}.json"
    assert p.stat().st_mode & 0o777 == 0o600 and p.parent.stat().st_mode & 0o777 == 0o700
    again = mc.save_box(env, "greg", {"kind": "gmail", "address": "G@x.example", "app_password": "b" * 16})
    assert again["id"] == box["id"]                                             # the same mailbox, a new login
    (only,) = mc.boxes(env, "greg")
    assert only["exclude"] == ["bank.example"] and only["app_password"] == "b" * 16   # a new login keeps them
    assert mc.remove_box(env, "greg", box["id"]) and mc.boxes(env, "greg") == []
    assert not mc.remove_box(env, "greg", box["id"]) and not mc.remove_box(env, "greg", "../../x")


def test_outlook_app_id(tmp_path):
    env = {"XDG_CONFIG_HOME": str(tmp_path)}
    assert mc.outlook_app(env) == ""
    with pytest.raises(mc.Refused):
        mc.set_outlook_app(env, "not-an-id")
    mc.set_outlook_app(env, "1A2B3C4D-1111-2222-3333-444455556666")
    assert mc.outlook_app(env) == "1a2b3c4d-1111-2222-3333-444455556666"


class FakeImap:
    good = ("g@x.example", "abcdefghijklmnop")

    def __init__(self, *a, **k): pass
    def login(self, user, pw):
        if (user, pw) != self.good:
            raise imaplib.IMAP4.error("AUTHENTICATIONFAILED")
    def select(self, box, readonly):
        assert readonly is True                                       # never changes anything
        return "OK", [b"42"]
    def logout(self): pass


def test_gmail_check():
    assert mc.gmail_check("g@x.example", "abcd efgh ijkl mnop", FakeImap) == 42
    for addr, pw in [("nope", "abcdefghijklmnop"), ("g@x.example", "short"), ("g@x.example", "abcdefghijklmnoq")]:
        with pytest.raises(mc.Refused):
            mc.gmail_check(addr, pw, FakeImap)


def test_outlook_wait():
    answers = iter([{"error": "authorization_pending"}, {"error": "slow_down"}, {"refresh_token": "r", "access_token": "a"}])
    clock = iter(range(0, 10000, 5))
    tok = mc.outlook_wait("cid", {"device_code": "d", "interval": 5, "expires_in": 900}, post=lambda u, f: next(answers),
                          sleep=lambda s: None, now=lambda: next(clock))
    assert tok["refresh_token"] == "r"
    with pytest.raises(mc.Refused, match="cancelled"):
        mc.outlook_wait("cid", {"device_code": "d"}, post=lambda u, f: {"error": "authorization_declined"},
                        sleep=lambda s: None, now=lambda: 0)


@pytest.fixture
def client(tmp_path, monkeypatch):
    env = {"XDG_CONFIG_HOME": str(tmp_path)}
    who = {"username": "greg", "role": "admin"}
    restarts = []
    monkeypatch.setattr(mc, "_user", lambda r: dict(who))
    monkeypatch.setattr(mc, "_env", lambda r: env)
    monkeypatch.setattr(mc, "_runtime", lambda r: None)
    monkeypatch.setattr(mc, "_agent_for", lambda rt, p: f"{p}-agent")

    async def restart(request, person, fresh):
        restarts.append((person, fresh))
    monkeypatch.setattr(mc, "_restart", restart)

    def check(address, password):
        if password != "abcdefghijklmnop":
            raise mc.Refused("Gmail did not accept it.")
        return 42
    monkeypatch.setattr(mc, "gmail_check", check)

    def start(client_id):
        if client_id.startswith("9188"):
            raise mc.Refused(mc.ms_reason({"error_description": "AADSTS700016: Application with identifier ..."}))
        return {"device_code": "d"}
    monkeypatch.setattr(mc, "outlook_start", start)

    def make():                       # a fresh app for each request (each runs in its own event loop)
        app = web.Application()
        app.router.add_get("/m", mc.handle_get)
        app.router.add_post("/m/gmail", mc.handle_gmail)
        app.router.add_post("/m/exclude", mc.handle_exclude)
        app.router.add_put("/m/drafts", mc.handle_drafts)
        app.router.add_put("/m/app", mc.handle_outlook_app)
        app.router.add_delete("/m", mc.handle_disconnect)
        return app
    return make, env, who, restarts


def call(make, method, path, body=None):
    async def go():
        async with TestClient(TestServer(make())) as c:
            r = await c.request(method, path, json=body)
            return r.status, await r.json()
    return asyncio.run(go())


def test_connect_gmail_then_status_never_returns_the_password(client):
    app, env, who, restarts = client
    assert call(app, "POST", "/m/gmail", {"address": "g@x.example", "app_password": "wrong"})[0] == 400
    assert mc.boxes(env, "greg") == [] and restarts == []
    s, out = call(app, "POST", "/m/gmail", {"address": "g@x.example", "app_password": "abcdefghijklmnop"})
    bid = out["id"]
    assert s == 200 and out == {"connected": True, "inbox": 42, "id": bid} and restarts == [(bid, False)]
    s, out = call(app, "GET", "/m")
    assert out["mailboxes"] == [{"id": bid, "kind": "gmail", "address": "g@x.example", "exclude": [], "health": None,
                                 "drafts": False, "can_draft": True, "drafts_state": "off", "can_send": True}]
    assert "abcdefghijklmnop" not in str(out)


def test_each_person_only_their_own(client):
    app, env, who, _ = client
    call(app, "POST", "/m/gmail", {"address": "g@x.example", "app_password": "abcdefghijklmnop"})
    bid = mc.boxes(env, "greg")[0]["id"]
    who["username"] = "bere"
    assert call(app, "GET", "/m")[1]["mailboxes"] == []
    assert call(app, "DELETE", "/m")[1] == {"disconnected": False}
    assert call(app, "DELETE", f"/m?box={bid}")[1] == {"disconnected": False}        # not hers
    assert call(app, "POST", "/m/exclude", {"box": bid, "sender": "x.example"})[0] == 409
    assert len(mc.boxes(env, "greg")) == 1


def test_exclude_and_disconnect(client):
    app, env, _, restarts = client
    assert call(app, "POST", "/m/exclude", {"sender": "bank.example"})[0] == 409            # nothing connected
    call(app, "POST", "/m/gmail", {"address": "g@x.example", "app_password": "abcdefghijklmnop"})
    bid = mc.boxes(env, "greg")[0]["id"]
    assert call(app, "POST", "/m/exclude", {"sender": "not a domain"})[0] == 400
    assert call(app, "POST", "/m/exclude", {"sender": "Bank.Example"})[1] == {"exclude": ["bank.example"], "id": bid}
    assert call(app, "POST", "/m/exclude", {"box": bid, "sender": "bank.example", "remove": True})[1] == {"exclude": [], "id": bid}
    assert call(app, "DELETE", "/m")[1] == {"disconnected": True}
    assert mc.boxes(env, "greg") == [] and restarts[-1] == (bid, True)


def test_several_mailboxes_each_with_its_own_private_senders(client):
    """F43: a second mailbox is added next to the first, not instead of it."""
    app, env, _, restarts = client
    first = call(app, "POST", "/m/gmail", {"address": "g@x.example", "app_password": "abcdefghijklmnop"})[1]["id"]
    second = call(app, "POST", "/m/gmail", {"address": "work@y.example", "app_password": "abcdefghijklmnop"})[1]["id"]
    mc.save_box(env, "greg", {"kind": "outlook", "address": "g@hotmail.example", "client_id": "c", "refresh_token": "r"})
    out = call(app, "GET", "/m")[1]
    assert [b["address"] for b in out["mailboxes"]] == ["g@x.example", "work@y.example", "g@hotmail.example"]
    assert call(app, "POST", "/m/exclude", {"sender": "bank.example"})[0] == 409        # which one?
    call(app, "POST", "/m/exclude", {"box": second, "sender": "bank.example"})
    by = {b["id"]: b for b in call(app, "GET", "/m")[1]["mailboxes"]}
    assert by[second]["exclude"] == ["bank.example"] and by[first]["exclude"] == []
    assert call(app, "DELETE", "/m")[1] == {"disconnected": False}                     # which one?
    assert call(app, "DELETE", f"/m?box={first}")[1] == {"disconnected": True}
    assert {b["address"] for b in mc.boxes(env, "greg")} == {"work@y.example", "g@hotmail.example"}
    assert restarts[-1] == (first, True)


def test_the_mailbox_from_before_f43_carries_over_without_reconnecting(client, tmp_path):
    app, env, _, _ = client
    old = tmp_path / "logos" / "mail" / "greg.json"
    old.parent.mkdir(parents=True)
    old.write_text('{"kind": "gmail", "address": "g@x.example", "app_password": "abcdefghijklmnop", "exclude": ["bank.example"]}')
    (box,) = call(app, "GET", "/m")[1]["mailboxes"]
    assert box["address"] == "g@x.example" and box["exclude"] == ["bank.example"] and not old.exists()
    (kept,) = mc.boxes(env, "greg")
    assert kept["carried_over"] is True and kept["app_password"] == "abcdefghijklmnop"


def test_only_an_admin_sets_the_outlook_app(client):
    app, env, who, _ = client
    who["role"] = "user"
    assert call(app, "PUT", "/m/app", {"client_id": "1a2b3c4d-1111-2222-3333-444455556666"})[0] == 403
    who["role"] = "admin"
    assert call(app, "PUT", "/m/app", {"client_id": "1a2b3c4d-1111-2222-3333-444455556666"})[1] == {"outlook_ready": True}
    assert call(app, "GET", "/m")[1]["outlook_ready"] is True


def test_a_tenant_id_is_refused_in_plain_words(client):
    app, env, who, _ = client
    s, out = call(app, "PUT", "/m/app", {"client_id": "9188040d-6c67-4c5b-b112-36a304b66dad"})
    assert s == 400 and "Directory (tenant) ID" in out["message"] and mc.outlook_app(env) == ""


def test_microsoft_codes_in_plain_words():
    assert "public client flows" in mc.ms_reason({"error_description": "AADSTS7000218: The request body must contain..."})
    assert mc.ms_reason({"error": "weird", "error_description": "Odd thing.\r\nTrace ID: x"}) == "Microsoft said: Odd thing."


def test_status_has_the_calendar_switch_once_mail_is_connected(client, monkeypatch):
    """C6: "Calendar events from email" on the person's own Email page, only with a mailbox and an agent that has their calendar."""
    from gateway import agent_settings_api as asa
    app, env, who, _ = client
    monkeypatch.setattr(mc, "_runtime", lambda r: object())
    views = {"greg-agent": {"agent": "greg-agent", "person": "greg", "value": False, "default": False,
                            "locked": None, "pending": False}}
    monkeypatch.setattr(asa, "mail_calendar_view", lambda rt, name: views.get(name))
    monkeypatch.setattr(mc, "_health", lambda rt: {})
    assert call(app, "GET", "/m")[1]["calendar"] is None                      # nothing connected yet
    call(app, "POST", "/m/gmail", {"address": "g@x.example", "app_password": "abcdefghijklmnop"})
    out = call(app, "GET", "/m")[1]["calendar"]
    assert out["agent"] == "greg-agent" and out["value"] is False and out["apply"] == {"state": "idle"}
    views.clear()                                                             # an agent without their calendar
    assert call(app, "GET", "/m")[1]["calendar"] is None


def test_the_drafts_switch_and_a_read_only_outlook_sign_in(client):
    """E3 step 1: drafts are off until the person turns them on, per mailbox. An Outlook sign-in from before 4 Dec has
    no Mail.ReadWrite: turning drafts on there says to reconnect, and the switch stays on through the reconnect."""
    from gateway import mail_host
    app, env, who, restarts = client
    gm = call(app, "POST", "/m/gmail", {"address": "g@x.example", "app_password": "abcdefghijklmnop"})[1]["id"]
    ol = mc.save_box(env, "greg", {"kind": "outlook", "address": "g@hotmail.example", "client_id": "c",
                                   "refresh_token": "r"})["id"]
    by = {b["id"]: b for b in call(app, "GET", "/m")[1]["mailboxes"]}
    assert (by[gm]["drafts"], by[gm]["can_draft"]) == (False, True)
    assert (by[ol]["drafts"], by[ol]["can_draft"], by[ol]["drafts_state"]) == (False, False, "off")
    assert call(app, "PUT", "/m/drafts", {"box": gm, "on": "yes"})[0] == 400
    s, out = call(app, "PUT", "/m/drafts", {"box": gm, "on": True})
    assert s == 200 and out["drafts_state"] == "on" and not out["needs_reconnect"] and restarts[-1] == (gm, False)
    s, out = call(app, "PUT", "/m/drafts", {"box": ol, "on": True})
    assert out["needs_reconnect"] and out["drafts_state"] == "reconnect"
    # Reconnected (a new sign-in for the same address): Mail.ReadWrite granted, the switch kept.
    mc.save_box(env, "greg", {"kind": "outlook", "address": "G@hotmail.example", "client_id": "c", "refresh_token": "r2",
                              "scope": "openid Mail.Read Mail.ReadWrite User.Read"})
    by = {b["id"]: b for b in call(app, "GET", "/m")[1]["mailboxes"]}
    assert by[ol]["drafts_state"] == "on" and len(by) == 2
    who["username"] = "robin"
    assert call(app, "PUT", "/m/drafts", {"box": gm, "on": False})[0] == 409           # not theirs
    assert mail_host.box_of(env, "greg", gm)["drafts"] is True


def test_new_outlook_sign_ins_ask_to_save_drafts_never_to_send():
    assert "Mail.ReadWrite" in mc.SCOPES and "Mail.Read" in mc.SCOPES.split() and "Send" not in mc.SCOPES


# ── E3 step 2: your own drafts, sent by you ─────────────────────────────────────────────────────

def test_sending_scope_is_asked_only_to_allow_sending():
    asked = []
    post = lambda url, fields: asked.append(fields["scope"]) or {"device_code": "d"}
    mc.outlook_start("cid", post)
    mc.outlook_start("cid", post, send=True)
    assert "Mail.Send" not in asked[0] and asked[1].split()[-1] == "Mail.Send" and asked[1].startswith(mc.SCOPES)


def test_reconnect_to_allow_sending_is_per_mailbox_and_kept_afterwards(client, monkeypatch):
    make, env, who, restarts = client
    mc.set_outlook_app(env, "1a2b3c4d-1111-2222-3333-444455556666")
    plain = mc.save_box(env, "greg", {"kind": "outlook", "address": "a@hotmail.example", "client_id": "c",
                                      "refresh_token": "r", "scope": "Mail.Read Mail.ReadWrite"})
    sender = mc.save_box(env, "greg", {"kind": "outlook", "address": "b@hotmail.example", "client_id": "c",
                                       "refresh_token": "r", "scope": "Mail.Read Mail.ReadWrite Mail.Send"})
    starts = []

    def start(client_id, send=False):
        starts.append(send)
        return {"device_code": "d", "user_code": "ABCD", "verification_uri": "https://example.org/device"}
    monkeypatch.setattr(mc, "outlook_start", start)

    async def flow(*a, **k):
        return None
    monkeypatch.setattr(mc, "_outlook_flow", flow)

    def app():
        a = web.Application()
        a.router.add_post("/m/outlook", mc.handle_outlook)
        a.router.add_get("/m", mc.handle_get)
        return a
    for body in (None, {"box": plain["id"]}, {"send": True}, {"box": plain["id"], "send": "yes"}):
        assert call(app, "POST", "/m/outlook", body)[0] == 200
    assert starts == [False, False, False, False]         # a new mailbox, a reconnect for drafts, no box, not a real yes
    s, out = call(app, "POST", "/m/outlook", {"box": plain["id"], "send": True})
    assert s == 200 and out["send"] is True and starts[-1] is True
    call(app, "POST", "/m/outlook", {"box": sender["id"]})               # one that could already send keeps it
    assert starts[-1] is True
    boxes = {b["address"]: b for b in call(app, "GET", "/m")[1]["mailboxes"]}
    assert boxes["a@hotmail.example"]["can_send"] is False and boxes["b@hotmail.example"]["can_send"] is True


def test_the_outbox_acts_only_as_the_person_signed_in(client, monkeypatch):
    make, env, who, restarts = client
    seen = []

    def service(rt, env_, person, body):
        seen.append((person, body))
        if body["op"] == "send" and not body.get("confirm_outside"):
            return 409, {"error": "refused", "code": "confirm_outside", "message": "outside", "outside": ["x@y.example"]}
        return 200, {"ok": True}
    monkeypatch.setattr(mc, "_service_drafts", service)

    def app():
        a = web.Application()
        a.router.add_get("/o", mc.handle_outbox)
        a.router.add_get("/o/{key}", mc.handle_outbox_one)
        a.router.add_put("/o/{key}", mc.handle_outbox_edit)
        a.router.add_delete("/o/{key}", mc.handle_outbox_discard)
        a.router.add_post("/o/{key}/send", mc.handle_outbox_send)
        a.router.add_post("/o/{key}/undo", mc.handle_outbox_undo)
        return a
    assert call(app, "GET", "/o")[0] == 200
    call(app, "GET", "/o/k1")
    call(app, "PUT", "/o/k1", {"version": "v", "subject": "S", "text": "T", "person": "bere", "op": "send"})
    s, out = call(app, "POST", "/o/k1/send", {"version": "v", "confirm_outside": "true", "person": "bere"})
    assert s == 409 and out["code"] == "confirm_outside" and out["outside"] == ["x@y.example"]
    call(app, "POST", "/o/k1/send", {"version": "v", "confirm_outside": True})
    call(app, "POST", "/o/k1/undo")
    call(app, "DELETE", "/o/k1")
    assert {p for p, _ in seen} == {"greg"}                                 # whatever the page sends
    assert [b["op"] for _, b in seen] == ["list", "view", "edit", "send", "send", "undo", "discard"]
    assert seen[2][1] == {"op": "edit", "key": "k1", "version": "v", "subject": "S", "text": "T"}
    assert seen[3][1]["confirm_outside"] is False and seen[4][1]["confirm_outside"] is True
    who["username"] = "bere"
    call(app, "GET", "/o/k1")
    assert seen[-1][0] == "bere"


def test_without_a_key_or_a_service_nothing_is_sent(tmp_path, monkeypatch):
    from gateway import mail_host
    monkeypatch.setattr(mail_host, "person_token", lambda env, person: "")
    status, out = mc._service_drafts(object(), {}, "greg", {"op": "send", "key": "k"})
    assert status == 503 and "message" in out
