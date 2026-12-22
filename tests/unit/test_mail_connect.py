"""F40: connecting your own mailbox from Settings › Email (gateway/mail_connect.py)."""
import asyncio
import imaplib
import json

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import mail_connect as mc


def test_files_are_private_and_keep_exclusions(tmp_path):
    env = {"XDG_CONFIG_HOME": str(tmp_path)}
    box = mc.save_box(env, "gary", {"kind": "gmail", "address": "g@x.example", "app_password": "a" * 16,
                                    "exclude": ["bank.example"]})
    p = tmp_path / "logos" / "mail" / "gary" / f"{box['id']}.json"
    assert p.stat().st_mode & 0o777 == 0o600 and p.parent.stat().st_mode & 0o777 == 0o700
    again = mc.save_box(env, "gary", {"kind": "gmail", "address": "G@x.example", "app_password": "b" * 16})
    assert again["id"] == box["id"]                                             # the same mailbox, a new login
    (only,) = mc.boxes(env, "gary")
    assert only["exclude"] == ["bank.example"] and only["app_password"] == "b" * 16   # a new login keeps them
    assert mc.remove_box(env, "gary", box["id"]) and mc.boxes(env, "gary") == []
    assert not mc.remove_box(env, "gary", box["id"]) and not mc.remove_box(env, "gary", "../../x")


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
    who = {"username": "gary", "role": "admin"}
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
    assert mc.boxes(env, "gary") == [] and restarts == []
    s, out = call(app, "POST", "/m/gmail", {"address": "g@x.example", "app_password": "abcdefghijklmnop"})
    bid = out["id"]
    assert s == 200 and out == {"connected": True, "inbox": 42, "id": bid} and restarts == [(bid, False)]
    s, out = call(app, "GET", "/m")
    assert out["mailboxes"] == [{"id": bid, "kind": "gmail", "address": "g@x.example", "exclude": [], "health": None,
                                 "drafts": True, "can_draft": True, "drafts_state": "on", "can_send": True}]
    assert "abcdefghijklmnop" not in str(out)


def test_each_person_only_their_own(client):
    app, env, who, _ = client
    call(app, "POST", "/m/gmail", {"address": "g@x.example", "app_password": "abcdefghijklmnop"})
    bid = mc.boxes(env, "gary")[0]["id"]
    who["username"] = "bela"
    assert call(app, "GET", "/m")[1]["mailboxes"] == []
    assert call(app, "DELETE", "/m")[1] == {"disconnected": False}
    assert call(app, "DELETE", f"/m?box={bid}")[1] == {"disconnected": False}        # not hers
    assert call(app, "POST", "/m/exclude", {"box": bid, "sender": "x.example"})[0] == 409
    assert len(mc.boxes(env, "gary")) == 1


def test_exclude_and_disconnect(client):
    app, env, _, restarts = client
    assert call(app, "POST", "/m/exclude", {"sender": "bank.example"})[0] == 409            # nothing connected
    call(app, "POST", "/m/gmail", {"address": "g@x.example", "app_password": "abcdefghijklmnop"})
    bid = mc.boxes(env, "gary")[0]["id"]
    assert call(app, "POST", "/m/exclude", {"sender": "not a domain"})[0] == 400
    assert call(app, "POST", "/m/exclude", {"sender": "Bank.Example"})[1] == {"exclude": ["bank.example"], "id": bid}
    assert call(app, "POST", "/m/exclude", {"box": bid, "sender": "bank.example", "remove": True})[1] == {"exclude": [], "id": bid}
    assert call(app, "DELETE", "/m")[1] == {"disconnected": True}
    assert mc.boxes(env, "gary") == [] and restarts[-1] == (bid, True)


def test_several_mailboxes_each_with_its_own_private_senders(client):
    """F43: a second mailbox is added next to the first, not instead of it."""
    app, env, _, restarts = client
    first = call(app, "POST", "/m/gmail", {"address": "g@x.example", "app_password": "abcdefghijklmnop"})[1]["id"]
    second = call(app, "POST", "/m/gmail", {"address": "work@y.example", "app_password": "abcdefghijklmnop"})[1]["id"]
    mc.save_box(env, "gary", {"kind": "outlook", "address": "g@hotmail.example", "client_id": "c", "refresh_token": "r"})
    out = call(app, "GET", "/m")[1]
    assert [b["address"] for b in out["mailboxes"]] == ["g@x.example", "work@y.example", "g@hotmail.example"]
    assert call(app, "POST", "/m/exclude", {"sender": "bank.example"})[0] == 409        # which one?
    call(app, "POST", "/m/exclude", {"box": second, "sender": "bank.example"})
    by = {b["id"]: b for b in call(app, "GET", "/m")[1]["mailboxes"]}
    assert by[second]["exclude"] == ["bank.example"] and by[first]["exclude"] == []
    assert call(app, "DELETE", "/m")[1] == {"disconnected": False}                     # which one?
    assert call(app, "DELETE", f"/m?box={first}")[1] == {"disconnected": True}
    assert {b["address"] for b in mc.boxes(env, "gary")} == {"work@y.example", "g@hotmail.example"}
    assert restarts[-1] == (first, True)


def test_the_mailbox_from_before_f43_carries_over_without_reconnecting(client, tmp_path):
    app, env, _, _ = client
    old = tmp_path / "logos" / "mail" / "gary.json"
    old.parent.mkdir(parents=True)
    old.write_text('{"kind": "gmail", "address": "g@x.example", "app_password": "abcdefghijklmnop", "exclude": ["bank.example"]}')
    (box,) = call(app, "GET", "/m")[1]["mailboxes"]
    assert box["address"] == "g@x.example" and box["exclude"] == ["bank.example"] and not old.exists()
    (kept,) = mc.boxes(env, "gary")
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
    views = {"gary-agent": {"agent": "gary-agent", "person": "gary", "value": False, "default": False,
                            "locked": None, "pending": False}}
    monkeypatch.setattr(asa, "mail_calendar_view", lambda rt, name: views.get(name))
    monkeypatch.setattr(mc, "_health", lambda rt: {})
    assert call(app, "GET", "/m")[1]["calendar"] is None                      # nothing connected yet
    call(app, "POST", "/m/gmail", {"address": "g@x.example", "app_password": "abcdefghijklmnop"})
    out = call(app, "GET", "/m")[1]["calendar"]
    assert out["agent"] == "gary-agent" and out["value"] is False and out["apply"] == {"state": "idle"}
    views.clear()                                                             # an agent without their calendar
    assert call(app, "GET", "/m")[1]["calendar"] is None


def test_the_drafts_switch_and_a_read_only_outlook_sign_in(client):
    """E3 step 1: one switch per mailbox; 13 Dec: on unless the person turned it off (a login file without ``drafts`` is
    a switch never touched). An Outlook sign-in from before 4 Dec has no Mail.ReadWrite: it says to reconnect, and the
    switch stays on through the reconnect. A person's own off is kept as off."""
    from gateway import mail_host
    app, env, who, restarts = client
    gm = call(app, "POST", "/m/gmail", {"address": "g@x.example", "app_password": "abcdefghijklmnop"})[1]["id"]
    ol = mc.save_box(env, "gary", {"kind": "outlook", "address": "g@hotmail.example", "client_id": "c",
                                   "refresh_token": "r"})["id"]
    by = {b["id"]: b for b in call(app, "GET", "/m")[1]["mailboxes"]}
    assert (by[gm]["drafts"], by[gm]["can_draft"], by[gm]["drafts_state"]) == (True, True, "on")
    assert (by[ol]["drafts"], by[ol]["can_draft"], by[ol]["drafts_state"]) == (True, False, "reconnect")
    assert call(app, "PUT", "/m/drafts", {"box": gm, "on": "yes"})[0] == 400
    s, out = call(app, "PUT", "/m/drafts", {"box": gm, "on": False})              # the person's own off: kept
    assert out["drafts"] is False and out["drafts_state"] == "off" and mail_host.box_of(env, "gary", gm)["drafts"] is False
    assert call(app, "GET", "/m")[1]["mailboxes"][0]["drafts_state"] == "off"
    s, out = call(app, "PUT", "/m/drafts", {"box": gm, "on": True})
    assert s == 200 and out["drafts_state"] == "on" and not out["needs_reconnect"] and restarts[-1] == (gm, False)
    s, out = call(app, "PUT", "/m/drafts", {"box": ol, "on": True})
    assert out["needs_reconnect"] and out["drafts_state"] == "reconnect"
    # Reconnected (a new sign-in for the same address): Mail.ReadWrite granted, the switch kept.
    mc.save_box(env, "gary", {"kind": "outlook", "address": "G@hotmail.example", "client_id": "c", "refresh_token": "r2",
                              "scope": "openid Mail.Read Mail.ReadWrite User.Read"})
    by = {b["id"]: b for b in call(app, "GET", "/m")[1]["mailboxes"]}
    assert by[ol]["drafts_state"] == "on" and len(by) == 2
    who["username"] = "robin"
    assert call(app, "PUT", "/m/drafts", {"box": gm, "on": False})[0] == 409           # not theirs
    assert mail_host.box_of(env, "gary", gm)["drafts"] is True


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
    plain = mc.save_box(env, "gary", {"kind": "outlook", "address": "a@hotmail.example", "client_id": "c",
                                      "refresh_token": "r", "scope": "Mail.Read Mail.ReadWrite"})
    sender = mc.save_box(env, "gary", {"kind": "outlook", "address": "b@hotmail.example", "client_id": "c",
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
        a.router.add_post("/o/{key}/now", mc.handle_outbox_now)
        return a
    assert call(app, "GET", "/o")[0] == 200
    call(app, "GET", "/o/k1")
    call(app, "PUT", "/o/k1", {"version": "v", "subject": "S", "text": "T", "person": "bela", "op": "send"})
    s, out = call(app, "POST", "/o/k1/send", {"version": "v", "confirm_outside": "true", "person": "bela"})
    assert s == 409 and out["code"] == "confirm_outside" and out["outside"] == ["x@y.example"]
    call(app, "POST", "/o/k1/send", {"version": "v", "confirm_outside": True})
    call(app, "POST", "/o/k1/undo")
    call(app, "DELETE", "/o/k1")
    assert {p for p, _ in seen} == {"gary"}                                 # whatever the page sends
    assert [b["op"] for _, b in seen] == ["list", "view", "edit", "send", "send", "undo", "discard"]
    assert seen[2][1] == {"op": "edit", "key": "k1", "version": "v", "subject": "S", "text": "T"}
    assert seen[3][1]["confirm_outside"] is False and seen[4][1]["confirm_outside"] is True
    assert seen[3][1]["wait"] == 300                                        # the default wait; never the page's word
    call(app, "POST", "/o/k1/send", {"version": "v", "confirm_outside": True, "wait": 0})
    assert seen.pop()[1]["wait"] == 300
    call(app, "POST", "/o/k1/now", {"person": "robin"})
    assert seen.pop() == ("gary", {"op": "send_now", "key": "k1"})
    who["username"] = "bela"
    call(app, "GET", "/o/k1")
    assert seen[-1][0] == "bela"


def test_without_a_key_or_a_service_nothing_is_sent(tmp_path, monkeypatch):
    from gateway import mail_host
    monkeypatch.setattr(mail_host, "person_token", lambda env, person: "")
    status, out = mc._service_drafts(object(), {}, "gary", {"op": "send", "key": "k"})
    assert status == 503 and "message" in out


# ── drafts in Notifications, and the wait before sending (4 Dec) ───────────────────────────────────────────────

DRAFTS = [{"key": "k1", "state": "saved", "saved": "2026-12-01T10:00:00Z", "reply_from": "Sam  Clerk", "agent": "quill",
           "subject": "SECRET subject", "to": "sam@example.org", "why": ""},
          {"key": "k2", "state": "failed", "saved": "2026-12-01T11:00:00Z", "reply_from": "", "agent": "quill",
           "why": "Logos restarted while it was waiting, so it was not sent."},
          {"key": "k3", "state": "waiting", "saved": "2026-12-01T12:00:00Z", "reply_from": "Lea", "due": 1.0},
          {"key": "k4", "state": "sent"}, {"key": "k5", "state": "discarded"}, {"key": "k6", "state": "gone"},
          {"key": "k7", "state": "sending"}, "junk", {"state": "saved"}]


def test_one_notification_per_waiting_draft_naming_only_the_sender():
    items = mc.draft_items(DRAFTS, 1000.0)
    assert [i["id"] for i in items] == ["maildraft:k1", "maildraft:k2:failed", "maildraft:k3"]
    one, failed, waiting = items
    assert one["title"] == "A reply to Sam Clerk is ready to send" and one["kind"] == "mail_draft"
    assert one["link"] == "#/settings/email/draft-k1" and one["type"] == "needs" and one["agent"] == "quill"
    assert failed["kind"] == "mail_not_sent" and failed["title"] == "Your reply was not sent"
    assert "restarted while it was waiting" in failed["text"] and failed["link"].endswith("draft-k2")
    assert waiting["title"] == "A reply to Lea is waiting to be sent" and "undo" in waiting["text"]
    blob = json.dumps(items)
    assert "SECRET" not in blob and "example.org" not in blob            # no subject, no address, no text
    assert mc.draft_items(None, 0) == [] and mc.draft_items({"x": 1}, 0) == []


def test_the_feed_asks_as_that_person_only_and_follows_send_and_discard(client, monkeypatch):
    make, env, who, restarts = client
    asked, state = [], {"gary": [dict(DRAFTS[0])], "robin": []}

    def service(rt, env_, person, body):
        asked.append((person, body["op"]))
        if body["op"] in ("discard", "send"):
            state[person] = []
        return 200, {"drafts": state.get(person, [])}
    monkeypatch.setattr(mc, "_service_drafts", service)
    monkeypatch.setattr(mc, "boxes", lambda env_, person: [{"address": "a@hotmail.example"}] if person != "nobox" else [])
    rt = type("Rt", (), {"env": env})()
    app_ = {}
    run = lambda who_, now=100.0: asyncio.run(mc.drafts_notifications(app_, rt, who_, now))
    assert [i["id"] for i in run("gary")] == ["maildraft:k1"]
    assert run("robin") == [] and run("nobox") == []                    # the owner only; no mailbox: not even asked
    assert asked == [("gary", "list"), ("robin", "list")]
    run("gary", 130.0)
    assert len(asked) == 2                                             # kept for a minute
    state["gary"] = []
    assert [i["id"] for i in run("gary", 170.0)] == [] and asked[-1] == ("gary", "list")
    # a Send or a Discard on the person's own screen drops their copy at once
    state["gary"] = [dict(DRAFTS[0])]
    app_.clear()
    assert len(run("gary", 200.0)) == 1

    made = []

    def routes():
        a = web.Application()
        a["mail_drafts_cache"] = dict(app_["mail_drafts_cache"])
        a.router.add_delete("/o/{key}", mc.handle_outbox_discard)
        made.append(a)
        return a
    assert call(routes, "DELETE", "/o/k1")[0] == 200
    assert "gary" not in made[0]["mail_drafts_cache"]                  # not the minute-old copy
    app_.clear()
    assert run("gary", 201.0) == []
    assert mc.drafts_notifications.__doc__ and asyncio.run(mc.drafts_notifications({}, None, "gary", 1.0)) == []


def test_a_silent_mail_service_shows_nothing_and_is_not_asked_again_at_once(client, monkeypatch):
    make, env, who, restarts = client
    n = []
    monkeypatch.setattr(mc, "boxes", lambda env_, person: [{}])
    monkeypatch.setattr(mc, "_service_drafts", lambda *a: (n.append(1), (503, {"error": "x"}))[1])
    rt, app_ = type("Rt", (), {"env": env})(), {}
    assert asyncio.run(mc.drafts_notifications(app_, rt, "gary", 1.0)) == []
    assert asyncio.run(mc.drafts_notifications(app_, rt, "gary", 2.0)) == [] and len(n) == 1


def test_a_failure_is_dated_from_when_it_was_first_seen(client, monkeypatch):
    make, env, who, restarts = client
    monkeypatch.setattr(mc, "boxes", lambda env_, person: [{}])
    monkeypatch.setattr(mc, "_service_drafts", lambda *a: (200, {"drafts": [dict(DRAFTS[1])]}))
    rt, app_ = type("Rt", (), {"env": env})(), {}
    first = asyncio.run(mc.drafts_notifications(app_, rt, "gary", 500.0))[0]
    again = asyncio.run(mc.drafts_notifications(app_, rt, "gary", 900.0))[0]
    assert first["ts"] == again["ts"] == 500.0 and first["type"] == "problem"


def test_the_wait_before_sending_is_one_of_the_choices():
    assert mc.send_wait({}) == 300 and mc.send_wait(None) == 300
    assert [mc.send_wait({"mail_send_wait": v}) for v in ("0", "10", "1800")] == [0, 10, 1800]
    assert [mc.send_wait({"mail_send_wait": v}) for v in ("7", "-1", "99999", 300, "x")] == [300] * 5
    from gateway import dashboard_api
    assert tuple(dashboard_api.PREFS["mail_send_wait"]) == mc.SEND_WAITS if hasattr(dashboard_api, "PREFS") else True


def test_drafts_to_send_is_quiet_by_default_and_a_reply_not_sent_alerts():
    from gateway import notify_prefs as np, notify_watch as nw
    g = {x["id"]: x for x in np.GROUPS}
    assert g["mail_drafts"]["name"] == "Drafts to send" and np.default_of(g["mail_drafts"]) == np.QUIET
    assert set(g["mail_drafts"]["levels"]) == {np.ALERT, np.QUIET, np.OFF}
    assert np.default_of(g["mail_not_sent"]) == np.ALERT
    assert np.FEED_KIND["mail_draft"] == "mail_drafts" and np.FEED_KIND["mail_not_sent"] == "mail_not_sent"
    assert {"mail_drafts", "mail_not_sent"} <= set(nw.WATCHED)
    assert np.level({}, "mail_drafts") == np.QUIET and np.level({"notify_levels": {"mail_drafts": np.OFF}}, "mail_drafts") == np.OFF
    assert np.level({"notify_levels": {"mail_drafts": "loud"}}, "mail_drafts") == np.QUIET


ANDROID = "Mozilla/5.0 (Linux; Android 14; Pixel 7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Mobile Safari/537.36"
IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1"
DESKTOP = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"


def test_the_mail_app_link_per_device():
    """13 Dec: Gmail opens the Gmail app on a phone too (it always went to the web page), the same way as Outlook."""
    from urllib.parse import unquote
    from gateway import mail_host as mh
    a = mh.app_link("gmail", "g@x.example", ANDROID)
    assert a.startswith("intent:#Intent;action=android.intent.action.MAIN;category=android.intent.category.LAUNCHER;package=com.google.android.gm;") and a.endswith(";end")
    assert "S.browser_fallback_url=" in a and unquote(a.split("S.browser_fallback_url=")[1][:-4]) == \
        "https://mail.google.com/mail/?authuser=g%40x.example#drafts"
    assert mh.app_link("gmail", "g@x.example", IPHONE) == "googlegmail://"
    assert mh.app_link("gmail", "g@x.example", DESKTOP) == "https://mail.google.com/mail/?authuser=g%40x.example#drafts"
    o = mh.app_link("outlook", "g@hotmail.example", ANDROID)
    assert o.startswith("intent://emails#Intent;scheme=ms-outlook;package=com.microsoft.office.outlook;")
    assert "outlook.live.com%2Fmail%2F0%2Fdrafts" in o and "hotmail" not in o
    assert mh.app_link("outlook", "g@hotmail.example", IPHONE) == "ms-outlook://emails"
    assert mh.app_link("outlook", "g@hotmail.example", DESKTOP) == "https://outlook.live.com/mail/0/drafts"
    assert mh.app_link("outlook", "", "") == "https://outlook.live.com/mail/0/drafts"


def test_mail_open_sends_only_the_owner_on_to_their_own_mail_app(client):
    """GET /mail/open?box=<id>, the agent's chat link: a redirect by device for the signed-in person's own mailbox;
    anyone else's (or no such id) is the same 404, which names nothing."""
    _, env, who, _ = client
    gm = mc.save_box(env, "gary", {"kind": "gmail", "address": "g@x.example", "app_password": "a" * 16})["id"]
    ol = mc.save_box(env, "gary", {"kind": "outlook", "address": "g@hotmail.example", "client_id": "c",
                                   "refresh_token": "r"})["id"]

    def get(path, ua):
        async def go():
            app = web.Application()
            app.router.add_get("/mail/open", mc.handle_open)
            async with TestClient(TestServer(app)) as c:
                r = await c.get(path, headers={"User-Agent": ua}, allow_redirects=False)
                return r.status, r.headers.get("Location", ""), await r.text(), r.headers.get("Cache-Control")
        return asyncio.run(go())

    s, loc, _, cache = get(f"/mail/open?box={gm}", ANDROID)
    assert s == 302 and "package=com.google.android.gm" in loc and cache == "no-store"
    assert get(f"/mail/open?box={gm}", IPHONE)[1] == "googlegmail://"
    assert get(f"/mail/open?box={gm}", DESKTOP)[1].startswith("https://mail.google.com/mail/?authuser=")
    assert get(f"/mail/open?box={ol}", ANDROID)[1].startswith("intent://emails#Intent;scheme=ms-outlook;")
    assert get(f"/mail/open?box={ol}", DESKTOP)[1] == "https://outlook.live.com/mail/0/drafts"
    who["username"] = "robin"                                          # someone else: not theirs
    for path in (f"/mail/open?box={gm}", "/mail/open?box=ffffffff", "/mail/open?box=../gary", "/mail/open"):
        s, loc, text, _ = get(path, DESKTOP)
        assert s == 404 and loc == "" and "example" not in text and gm not in text


# ── 14 Dec: a draft sent from the mail app stops waiting here ─────────────────────────────────────────────────────

def test_a_saved_draft_answered_since_is_no_notification():
    answered = [{**DRAFTS[0], "answered": True}, {**DRAFTS[1], "answered": True}, {**DRAFTS[2], "answered": True}]
    assert [i["id"] for i in mc.draft_items(answered, 1000.0)] == ["maildraft:k3"]      # one being sent stays


def test_check_after_the_mail_app_drops_the_copy_and_takes_the_alert_back(client, monkeypatch):
    from gateway import notify_watch
    make, env, who, restarts = client
    seen, taken = [], []
    answer = {"pending": True}

    def service(rt, env_, person, body):
        seen.append((person, body))
        return 200, {"key": body.get("key"), "state": "sent", **answer}
    monkeypatch.setattr(mc, "_service_drafts", service)

    async def withdraw(app, username, keys):
        taken.append((username, keys))
        return 1
    monkeypatch.setattr(notify_watch, "withdraw", withdraw)
    made = []

    def app():
        a = web.Application()
        a["mail_drafts_cache"] = {"gary": (0, [])}
        a.router.add_post("/o/{key}/check", mc.handle_outbox_check)
        a.router.add_get("/o/{key}", mc.handle_outbox_one)
        made.append(a)
        return a
    s, out = call(app, "POST", "/o/k1/check", {"person": "bela"})
    assert s == 200 and seen[-1] == ("gary", {"op": "check", "key": "k1"}) and taken == []
    assert "gary" not in made[-1]["mail_drafts_cache"]
    answer["pending"] = False
    call(app, "POST", "/o/k1/check")
    assert taken == [("gary", ["maildraft:k1", "maildraft:k1:failed"])]
    call(app, "GET", "/o/k1")                                        # opening a draft may find it gone: no stale copy
    assert "gary" not in made[-1]["mail_drafts_cache"]
