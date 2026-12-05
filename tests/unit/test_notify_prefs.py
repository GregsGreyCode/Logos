"""Muting notifications by kind (30 Nov): gateway/notify_prefs.py, and where it is applied."""
import asyncio
import json
import time

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import dashboard_api as d
from gateway import notify_prefs as np
from gateway import push


class Db:
    """user_settings.ui_prefs, per login, as gateway/auth/db.py keeps it."""

    def __init__(self):
        self.rows = {}
        self.users = {"alex": {"id": "u1"}, "sam": {"id": "u2"}}

    def get_user_settings(self, uid):
        return self.rows.get(uid)

    def update_user_settings(self, uid, **fields):
        self.rows.setdefault(uid, {}).update(fields)

    def get_user_by_username(self, name):
        return self.users.get(name)


@pytest.fixture
def db(monkeypatch):
    fake = Db()
    monkeypatch.setattr(d, "auth_db", fake)
    import gateway.auth.db as real
    monkeypatch.setattr(real, "get_user_by_username", fake.get_user_by_username)
    return fake


@pytest.fixture
def as_user(monkeypatch):
    def set_user(uid, name, role="user"):
        monkeypatch.setattr(d, "_user", lambda r: {"id": uid, "username": name, "display_name": name, "role": role})
    return set_user


def put(body):
    async def run():
        app = web.Application()
        app.router.add_put("/api/v2/me/prefs", d.handle_set_prefs)
        async with TestClient(TestServer(app)) as c:
            return (await c.put("/api/v2/me/prefs", json=body)).status
    return asyncio.run(run())


# ── the choices ──────────────────────────────────────────────────────────────────────────────

def test_choices_are_kept_per_person(db, as_user):
    as_user("u1", "alex")
    assert put({"notify_levels": {"brain": "off", "agent_messages": "quiet"}}) == 200
    as_user("u2", "sam")
    assert put({"notify_levels": {"agent_messages": "off"}, "conversations_off": ["fyi"]}) == 200
    alex, sam = d.prefs_of("u1"), d.prefs_of("u2")
    assert alex["notify_levels"] == {"brain": "off", "agent_messages": "quiet"} and "conversations_off" not in alex
    assert sam["notify_levels"] == {"agent_messages": "off"} and sam["conversations_off"] == ["fyi"]
    assert np.level(alex, "agent_messages") == "quiet" and np.level(sam, "agent_messages") == "off"
    assert np.level(sam, "brain") == "show"                              # not chosen: the default


def test_what_cannot_be_switched_off_is_refused(db, as_user):
    as_user("u1", "alex")
    for group in ("speaker", "network", "requests", "people_messages"):
        assert put({"notify_levels": {group: "off"}}) == 400, group
        assert put({"notify_levels": {group: "quiet"}}) == 200, group
    assert put({"notify_levels": {"brain": "alert"}}) == 400               # never reaches a phone: Show or Off only
    assert put({"notify_levels": {"nonsense": "off"}}) == 400
    assert put({"conversations_off": ["answer"]}) == 400                   # answers follow their request
    assert put({"notify_mute_until": time.time() + 30 * 86400}) == 400     # a pause ends within two days
    assert d.prefs_of("u1")["notify_levels"] == {"people_messages": "quiet"}      # the last good one; bad ones changed nothing


def test_unknown_kinds_default_to_alert():
    assert np.level({}, "something-new") == "alert"
    assert np.level({"notify_levels": {"brain": "off"}}, None) == "alert"
    assert np.should_push({"notify_levels": {g["id"]: g["levels"][-1] for g in np.GROUPS}}, "something-new")
    items = [{"id": "x", "kind": "something-new"}, {"id": "b", "kind": "brain"}]
    assert [i["id"] for i in np.filter_items(items, {"notify_levels": {"brain": "off"}})] == ["x"]


def test_a_stored_choice_that_is_no_longer_allowed_reads_as_the_default(db):
    db.rows["u1"] = {"ui_prefs": json.dumps({"notify_levels": {"speaker": "off"}, "motion": "calm"})}
    prefs = d.prefs_of("u1")
    assert "notify_levels" not in prefs and np.level(prefs, "speaker") == "alert"


def test_settings_list_says_which_cannot_be_switched_off():
    out = np.settings_for({"notify_levels": {"voice": "quiet"}}, is_admin=False)
    by = {g["id"]: g for g in out["groups"]}
    assert "updates" not in by                                           # only whoever manages Logos installs them
    assert by["voice"]["level"] == "quiet" and by["voice"]["locked"] is None
    for g in ("speaker", "network", "requests"):
        assert "off" not in by[g]["levels"] and by[g]["locked"]
    assert [c["id"] for c in out["conversations"]] == ["fyi", "question", "reminder", "shared_change"]
    assert out["mute_until"] is None
    assert "updates" in {g["id"] for g in np.settings_for({}, is_admin=True)["groups"]}


def test_health_row_follows_the_health_permission_not_updates(monkeypatch):
    """A household admin has ``updates`` but not ``health`` (Logos admin only): they see Logos updates, never
    Logos health, whose alert only ever goes to whoever manages Logos (gateway/health.py)."""
    from gateway.auth import rbac
    monkeypatch.setattr(rbac, "household_admin_of", lambda u: ["h1"] if u.get("username") == "alex" else [])
    ids = lambda user: {g["id"] for g in np.settings_for({}, lambda cap: rbac.is_admin(user, cap))["groups"]}
    household_admin = {"role": "member", "username": "alex"}
    assert "updates" in ids(household_admin) and "health" not in ids(household_admin)
    assert np.GROUP["health"]["admin"] == "health" and np.GROUP["updates"]["admin"] == "updates"
    assert {"health", "updates"} <= ids({"role": "admin"})
    assert "health" not in ids({"role": "member", "username": "sam"})
    assert "updates" not in ids({"role": "member", "username": "sam"})


# ── phone alerts ─────────────────────────────────────────────────────────────────────────────

def test_push_only_at_alert_and_not_while_paused():
    assert np.should_push({}, "agent_messages")
    assert not np.should_push({"notify_levels": {"agent_messages": "quiet"}}, "agent_messages")
    assert not np.should_push({"notify_levels": {"agent_messages": "off"}}, "agent_messages")
    assert not np.should_push({}, "brain")                               # Show: never on a phone
    paused = {"notify_mute_until": time.time() + 3600}
    assert not np.should_push(paused, "agent_messages") and not np.should_push(paused, "voice")
    assert np.should_push(paused, "speaker") and np.should_push(paused, "network")      # safety, a blocked agent
    assert not np.should_push({**paused, "notify_levels": {"speaker": "quiet"}}, "speaker")
    assert np.should_push({"notify_mute_until": time.time() - 1}, "agent_messages")     # over


@pytest.fixture
def app(tmp_path, monkeypatch):
    sent = []

    async def fake_send(session, sub, message, key):
        sent.append((sub["username"], message))
        return 201
    monkeypatch.setattr(push, "send", fake_send)
    monkeypatch.setattr(push, "alerts_private", lambda who: False)
    a = web.Application()
    push.register(a, tmp_path)
    a["sent"] = sent
    return a


def notify(app, steps):
    """Post Matrix notifications in turn: ``steps`` is [(before, sender, pushkeys)]; returns who got each."""
    async def run():
        got = []
        async with TestClient(TestServer(app)) as client:
            for before, sender, keys in steps:
                before()
                app["sent"].clear()
                r = await client.post(push.NOTIFY_PATH, json={"notification": {
                    "event_id": "$e", "room_id": "!r", "sender": sender, "sender_display_name": "Someone", "counts": {"unread": 1},
                    "devices": [{"app_id": "logos.web", "pushkey": k} for k in keys]}})
                assert (await r.json()) == {"rejected": []}               # held back is not rejected
                got.append(sorted(w for w, _ in app["sent"]))
        return got
    return asyncio.run(run())


def test_matrix_alerts_follow_each_persons_choice(app, db):
    store = app["push_store"]
    a, s = store.add("alex", "https://push.example/1", "p", "a", "Phone"), store.add("sam", "https://push.example/2", "p", "a", "Phone")
    quiet = lambda: db.rows.__setitem__("u1", {"ui_prefs": json.dumps({"notify_levels": {"agent_messages": "quiet"}})})
    paused = lambda: db.rows.__setitem__("u2", {"ui_prefs": json.dumps({"notify_mute_until": time.time() + 600})})
    got = notify(app, [(quiet, "@house-agent:example.org", [a, s]),        # alex: agents' messages quiet
                       (lambda: None, "@sam:example.org", [a, s]),          # a person's message: its own kind
                       (paused, "@sam:example.org", [a, s])])               # sam paused
    assert got == [["sam"], ["alex", "sam"], ["alex"]]


def test_direct_alerts_skip_quiet_and_off(app, db):
    store = app["push_store"]
    store.add("alex", "https://push.example/1", "p", "a", "Phone")
    db.rows["u1"] = {"ui_prefs": json.dumps({"notify_levels": {"voice": "off", "speaker": "quiet"}})}

    async def run():
        async with TestClient(TestServer(app)):
            return [await push.send_to(app, "alex", g, {"title": "t"}) for g in ("voice", "speaker", "network")]
    assert asyncio.run(run()) == [0, 0, 1]


# ── at the house speaker (2 Dec) ───────────────────────────────────────────────────────

def _lv(level=None, **more):
    return {**({"notify_levels": {"speaker_chat": level}} if level else {}), **more}


@pytest.mark.parametrize("level, spoke, late, alerts", [
    # your own exchange: never, you were there; a late answer alerts you unless you chose Off
    ("alert", "alex", False, False), ("quiet", "alex", False, False), ("off", "alex", False, False),
    ("alert", "alex", True, True), ("quiet", "alex", True, True), ("off", "alex", True, False),
    # someone else's: by your choice, late or not
    ("alert", "sam", False, True), ("quiet", "sam", False, False), ("off", "sam", False, False),
    ("alert", "sam", True, True), ("quiet", "sam", True, False), ("off", "sam", True, False),
    # a voice not recognised: someone else's for everyone, even late
    ("alert", None, False, True), ("quiet", None, False, False), ("off", None, False, False),
    ("alert", None, True, True), ("quiet", None, True, False), ("off", None, True, False),
])
def test_speaker_chat_alerts(level, spoke, late, alerts):
    assert np.speaker_chat_alerts(_lv(level), "alex", spoke, late) is alerts


def test_speaker_chat_is_quiet_by_default_and_a_pause_holds_it_back():
    assert np.level({}, "speaker_chat") == "quiet"
    assert not np.speaker_chat_alerts({}, "alex", "sam", False)
    assert np.speaker_chat_alerts({}, "alex", "ALEX", True)                    # whatever the case
    paused = {"notify_mute_until": time.time() + 600}
    assert not np.speaker_chat_alerts(_lv("alert", **paused), "alex", "sam", False)
    assert not np.speaker_chat_alerts(_lv(**paused), "alex", "alex", True)
    by = {g["id"]: g for g in np.settings_for({}, is_admin=False)["groups"]}
    assert by["speaker_chat"]["levels"] == ["alert", "quiet", "off"] and by["speaker_chat"]["level"] == "quiet"
    assert by["speaker_chat"]["name"] == "At the house speaker" and by["speaker_chat"]["locked"] is None
    assert np.valid("notify_levels", {"speaker_chat": "off"}) and not np.valid("notify_levels", {"speaker_chat": "loud"})


def test_a_speaker_exchange_alerts_by_whose_it_was(app, db, monkeypatch):
    """The Matrix push for an exchange the agent's plugin said was at the speaker (alert_text.py)."""
    from gateway import alert_text as at
    at.register(app)
    monkeypatch.setattr(at, "WAIT_S", 0.05)
    store = app["push_store"]
    a, s = store.add("alex", "https://push.example/1", "p", "a", "Phone"), store.add("sam", "https://push.example/2", "p", "a", "Phone")
    db.rows["u2"] = {"ui_prefs": json.dumps({"notify_levels": {"speaker_chat": "alert"}})}       # sam: Alert; alex: Quiet

    def note(event, user, late, agent="house"):
        def put():
            app["alert_speaker"].put(event, agent, f"{int(late)}:{user}")
            app["alert_text"].put(event, agent, "Heard at the house speaker")
        return put

    async def run():
        got = []
        async with TestClient(TestServer(app)) as client:
            for event, before in [("$own", note("$own", "alex", False)), ("$late", note("$late", "alex", True)),
                                  ("$sams", note("$sams", "sam", False)), ("$nobody", note("$nobody", "", False)),
                                  ("$other", note("$other", "alex", False, agent="other")), ("$plain", lambda: None)]:
                before()
                app["sent"].clear()
                await client.post(push.NOTIFY_PATH, json={"notification": {
                    "event_id": event, "room_id": "!r", "sender": "@house-agent:example.org", "sender_display_name": "House",
                    "counts": {"unread": 1}, "devices": [{"app_id": "logos.web", "pushkey": k} for k in (a, s)]}})
                got.append(sorted(w for w, _ in app["sent"]))
        return got
    got = asyncio.run(run())
    assert got == [["sam"],             # alex spoke: not alex; sam chose Alert
                   ["alex", "sam"],     # a late answer: alex asked (Quiet still alerts the asker), sam by Alert
                   [],                  # sam's own; alex is Quiet
                   ["sam"],             # a voice not recognised: by each one's choice
                   ["alex", "sam"],     # another agent's note does not count: an agent's message as before
                   ["alex", "sam"]]     # no note: an agent's message as before (Alert by default)


# ── the feeds ────────────────────────────────────────────────────────────────────────────────

def test_notifications_leave_out_what_is_off():
    items = [{"id": "1", "kind": "brain"}, {"id": "2", "kind": "conflict"}, {"id": "3", "kind": "widget"},
             {"id": "4", "kind": "speaker_claim"}, {"id": "5", "kind": "agent_down"}]
    prefs = {"notify_levels": {"brain": "off", "homelab": "show"}}
    assert [i["id"] for i in np.filter_items(items, prefs)] == ["3", "4", "5"]
    assert np.hidden_groups(prefs) == ["brain"]
    assert np.filter_items(items, {}) == items


def test_agent_conversations_leave_out_what_is_off_but_never_a_request_waiting_on_you():
    log = [{"id": 1, "kind": "fyi"}, {"id": 2, "kind": "question"}, {"id": 3, "kind": "question"}, {"id": 4, "kind": "reminder"}]
    waiting = [{"id": 3, "kind": "question"}]
    kept = np.filter_log(log, waiting, {"conversations_off": ["fyi", "question"]})
    assert [m["id"] for m in kept] == [3, 4]
    assert np.filter_log(log, waiting, {}) == log


def test_the_noticeboard_api_filters_for_the_person(db, as_user, monkeypatch):
    as_user("u1", "alex")
    db.rows["u1"] = {"ui_prefs": json.dumps({"conversations_off": ["question", "fyi"]})}
    log = [{"id": 1, "kind": "fyi"}, {"id": 2, "kind": "question"}, {"id": 3, "kind": "question"}]

    async def board(request):
        return [log[2]], log, {"id": "u1", "username": "alex"}
    monkeypatch.setattr(d, "_noticeboard", board)

    async def run():
        app = web.Application()
        app.router.add_get("/api/v2/noticeboard", d.handle_noticeboard)
        async with TestClient(TestServer(app)) as c:
            return await (await c.get("/api/v2/noticeboard")).json()
    out = asyncio.run(run())
    assert [m["id"] for m in out["log"]] == [3] and [m["id"] for m in out["waiting"]] == [3]


def test_the_noticeboard_log_comes_in_pages_and_still_leaves_out_what_is_off(db, as_user, monkeypatch):
    as_user("u1", "alex")
    db.rows["u1"] = {"ui_prefs": json.dumps({"conversations_off": ["fyi"]})}
    log = [{"id": i, "kind": "fyi" if i % 10 == 0 else "question"} for i in range(120, 0, -1)]   # newest first

    async def board(request):
        return [], log, {"id": "u1", "username": "alex"}
    monkeypatch.setattr(d, "_noticeboard", board)

    async def run(q):
        app = web.Application()
        app.router.add_get("/api/v2/noticeboard", d.handle_noticeboard)
        async with TestClient(TestServer(app)) as c:
            return await (await c.get("/api/v2/noticeboard" + q)).json()
    first = asyncio.run(run("?limit=50"))
    ids = [m["id"] for m in first["log"]]
    assert len(ids) == 50 and ids[0] == 119 and first["more"] is True and all(i % 10 for i in ids)
    second = asyncio.run(run(f"?before={ids[-1]}&limit=50"))
    assert second["log"][0]["id"] < ids[-1] and len(second["log"]) == 50 and second["more"] is True
    last = asyncio.run(run(f"?before={second['log'][-1]['id']}&limit=50"))
    assert 0 < len(last["log"]) < 50 and last["more"] is False
    assert len(ids) + len(second["log"]) + len(last["log"]) == 108          # 120 less the 12 switched off
    everything = asyncio.run(run(""))
    assert len(everything["log"]) == 108 and "more" not in everything
    assert asyncio.run(run("?before=abc"))["log"] == everything["log"]       # a bad number: as if not given


def test_chat_mutes_are_checked_and_end_on_time():
    import time as _t
    from gateway import notify_prefs as np
    now = _t.time()
    ok = {"!g:x": {"mode": "mentions", "until": 0}, "!d:x": {"mode": "all", "until": now + 3600}}
    assert np.valid("chat_mutes", ok) is True
    assert np.valid("chat_mutes", {"!g:x": {"mode": "loud", "until": 0}}) is False
    assert np.valid("chat_mutes", {"not-a-room": {"mode": "all", "until": 0}}) is False
    assert np.valid("chat_mutes", {"!g:x": {"mode": "all", "until": now + 30 * 86400}}) is False
    assert np.valid("chat_mutes", {"!g:x": {"mode": "all"}}) is False
    prefs = {"chat_mutes": ok}
    assert np.chat_mute(prefs, "!g:x") == "mentions" and np.chat_mute(prefs, "!d:x") == "all"
    assert np.chat_mute(prefs, "!d:x", now=now + 7200) is None              # its hour is over
    assert np.chat_mute(prefs, "!other:x") is None and np.chat_mute({}, "!g:x") is None
    assert np.chat_allows(prefs, "!g:x", mentioned=True) and not np.chat_allows(prefs, "!g:x", mentioned=False)
    assert not np.chat_allows(prefs, "!d:x", mentioned=True) and np.chat_allows(prefs, "!other:x", mentioned=False)


def test_names_person():
    from gateway.notify_prefs import names_person
    assert names_person("Greg, the bins", ["greg", "Greg"]) and names_person("ask @greg", ["greg"])
    assert not names_person("Gregory said", ["greg"]) and not names_person("", ["greg"]) and not names_person("hi", ["g"])


def test_each_kind_has_one_short_line():
    # Settings shows one short line a row (2 Dec: progressive disclosure); the whole text is behind the row's ⓘ.
    for g in np.settings_for({}, is_admin=True)["groups"]:
        assert g["short"] and len(g["short"].split()) <= 12, g["id"]
