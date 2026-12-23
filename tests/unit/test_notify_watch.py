"""Calendar notifications, phone alerts for problems, per-widget homelab lines and the person's morning (30 Nov):
gateway/notify_watch.py, gateway/notify_prefs.py, gateway/agent_prefs.py."""
import asyncio
import datetime as dt
import json
import time
import types

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import agent_prefs, alert_text, home, notify_prefs as np, notify_watch as nw, push
from gateway import dashboard_api as d


# ── per-widget homelab lines, defaults ───────────────────────────────────────────────────────

def test_problems_and_homelab_default_to_quiet_and_may_alert():
    assert np.level({}, "agent_problems") == "quiet" and np.level({}, "homelab") == "quiet"
    assert not np.should_push({}, "agent_problems")                       # as before: no phone alert
    assert np.should_push({"notify_levels": {"agent_problems": "alert"}}, "agent_problems")
    assert np.valid("notify_levels", {"homelab": "alert", "agent_problems": "off"})
    # what was chosen before these could alert ("show") still reads, as Quiet
    assert np.valid("notify_levels", {"homelab": "show"}) and np.level({"notify_levels": {"homelab": "show"}}, "homelab") == "quiet"
    assert np.level({}, "calendar_suggestions") == "alert" and np.level({}, "birthdays") == "quiet"


def test_each_widget_has_its_own_line_and_falls_back_to_homelab():
    assert np.valid("notify_levels", {"widget:services": "alert", "widget:backups": "off"})
    assert not np.valid("notify_levels", {"widget:bookmarks": "alert"})      # cannot raise a problem
    assert not np.valid("notify_levels", {"widget:services": "show"})
    item = {"id": "widget-services", "kind": "widget"}
    assert np.item_group(item) == "widget:services"
    prefs = {"notify_levels": {"widget:services": "alert", "homelab": "off"}}
    assert np.level(prefs, "widget:services") == "alert" and np.level(prefs, "widget:backups") == "off"
    assert np.should_push(prefs, "widget:services") and not np.should_push(prefs, "widget:backups")
    items = [item, {"id": "widget-backups", "kind": "widget"}]
    assert [i["id"] for i in np.filter_items(items, prefs)] == ["widget-services"]
    out = np.settings_for(prefs, True, widgets=[("services", "Services"), ("backups", "Backups")])
    lab = next(g for g in out["groups"] if g["id"] == "homelab")
    assert [(w["id"], w["level"]) for w in lab["widgets"]] == [("widget:services", "alert"), ("widget:backups", "off")]


def test_only_set_up_widgets_that_can_raise_a_problem_are_listed(tmp_path):
    from gateway import widgets
    path = tmp_path / "widgets.json"
    path.write_text(json.dumps({"services": {"list": "x"}, "servers": {"url": "x"}, "bookmarks": {"links": "x"}}))
    assert widgets.problem_widgets(True, path) == [("services", "Services"), ("servers", "Servers"), ("backups", "Backups")]
    assert widgets.problem_widgets(False, path) == [("services", "Services")]      # Servers and Backups: admin only


def test_morning_time():
    assert np.valid("morning_time", "06:30") and np.valid("morning_time", "23:59")
    assert not np.valid("morning_time", "6:30") and not np.valid("morning_time", "24:00") and not np.valid("morning_time", 7)
    assert np.morning_time({}) == "07:00" and np.morning_time({"morning_time": "08:15"}) == "08:15"
    assert np.settings_for({"morning_time": "08:15"}, False)["morning_time"] == "08:15"
    # weekdays and weekends apart (30 Nov): 07:00 both unless set
    prefs = {"morning_time": "06:45", "morning_time_weekend": "09:00"}
    assert np.valid("morning_time_weekend", "09:00") and not np.valid("morning_time_weekend", "9")
    assert np.morning_time({}, weekend=True) == "07:00"
    assert np.morning_on(prefs, dt.date(2026, 12, 4)) == "06:45"         # a Friday
    assert np.morning_on(prefs, dt.date(2026, 12, 5)) == "09:00"         # a Saturday
    assert np.settings_for(prefs, False)["morning_time_weekend"] == "09:00"


def test_birthdays_say_quiet_keeps_the_phone_quiet():
    text = np.GROUP["birthdays"]["text"]
    assert "Shown in Notifications; your phone stays quiet" in text


# ── calendar items ───────────────────────────────────────────────────────────────────────────

AGENTS = {"alex": {"owners": ["alex"], "definition": {"timezone": "UTC"}},
          "house": {"owners": ["alex", "sam"], "definition": {"timezone": "UTC"}}}


def test_calendar_suggestions_and_birthdays_today_and_tomorrow(monkeypatch):
    now = dt.datetime(2026, 12, 1, 12, 0, tzinfo=dt.timezone.utc).timestamp()
    monkeypatch.setattr(home, "drafts", lambda rt, user: {"drafts": [
        {"id": "d1", "title": "Dentist", "start": "2026-12-05T09:30", "sender": "clinic@example.org"}]})
    asked = []

    def rng(rt, name, definition, user, start, end):
        asked.append((name, user, start, end))
        return {"today": start, "events": [
            {"id": "birthdays/a", "calendar": "birthdays", "title": "Sam's birthday", "start": "2026-12-01"},
            {"id": "anniversaries/b", "calendar": "anniversaries", "title": "Wedding anniversary", "start": "2026-12-02"},
            {"id": "household/c", "calendar": "household", "title": "Bins", "start": "2026-12-01"},
            {"id": "birthdays/d", "calendar": "birthdays", "title": "Too late", "start": "2026-12-03"}]}
    monkeypatch.setattr(home, "calendar_range", rng)
    items = nw.calendar_items_now(object(), AGENTS, "alex", {"morning_time": "08:00"}, now)
    assert asked == [("alex", "alex", "2026-12-01", "2026-12-02")]      # with the person's own keys: what they may see
    by = {i["id"]: i for i in items}
    assert by["draft:d1"]["kind"] == "calendar_draft" and "Dentist" in by["draft:d1"]["title"]
    assert "Sat 5 Dec, 09:30" in by["draft:d1"]["text"] and "from an email" in by["draft:d1"]["text"]
    assert by["birthday:birthdays/a:2026-12-01"]["title"] == "Today: Sam's birthday"
    assert by["birthday:anniversaries/b:2026-12-02"]["title"] == "Tomorrow: Wedding anniversary"
    assert len(items) == 3                                                  # no ordinary event, nothing after tomorrow
    morning = dt.datetime(2026, 12, 1, 8, 0, tzinfo=dt.timezone.utc).timestamp()
    assert by["birthday:birthdays/a:2026-12-01"]["not_before"] == morning
    # on a Saturday, the weekend's morning
    sat = dt.datetime(2026, 12, 5, 6, 0, tzinfo=dt.timezone.utc).timestamp()
    monkeypatch.setattr(home, "calendar_range", lambda rt, n, de, u, s, e: {"events": [
        {"id": "birthdays/a", "calendar": "birthdays", "title": "Sam's birthday", "start": "2026-12-05"}]})
    got = nw.calendar_items_now(object(), AGENTS, "alex", {"morning_time": "08:00", "morning_time_weekend": "09:30"}, sat)
    bday = next(i for i in got if i["kind"] == "birthday")
    assert bday["not_before"] == dt.datetime(2026, 12, 5, 9, 30, tzinfo=dt.timezone.utc).timestamp()
    monkeypatch.setattr(home, "calendar_range", rng)
    # the calendars switched off on the Calendar screen stay off here
    hidden = nw.calendar_items_now(object(), AGENTS, "alex", {"calendar_hidden": ["birthdays"]}, now)
    assert [i["id"] for i in hidden if i["kind"] == "birthday"] == ["birthday:anniversaries/b:2026-12-02"]


def test_no_calendar_no_items(monkeypatch):
    monkeypatch.setattr(home, "drafts", lambda rt, user: {"error": "no_calendar"})
    monkeypatch.setattr(home, "calendar_range", lambda *a: {"error": "no_calendar"})
    assert nw.calendar_items_now(object(), AGENTS, "alex", {}, time.time()) == []


# ── the phone-alert watch ────────────────────────────────────────────────────────────────────

class Store:
    folder = None

    def usernames(self):
        return ["alex"]


@pytest.fixture
def watch(monkeypatch, tmp_path):
    feed = {"items": []}
    sent = []

    async def items(request, user, for_alerts=False):
        assert for_alerts
        return [dict(i) for i in feed["items"]]
    monkeypatch.setattr(d, "notification_items", items)
    import gateway.auth.db as auth_db
    monkeypatch.setattr(auth_db, "get_user_by_username", lambda name: {"id": "u1", "role": "admin", "status": "active"})

    async def send_to(app, username, group, message):
        sent.append((group, message["title"]))
        return 1
    monkeypatch.setattr(push, "send_to", send_to)
    store = Store()
    store.folder = tmp_path
    app = {"push_store": store}
    return app, feed, sent


def run(app, now=None):
    return asyncio.run(nw.watch_once(app, now))


def test_each_new_item_alerts_once_and_a_cleared_problem_may_alert_again(watch):
    app, feed, sent = watch
    down = {"id": "down:alex", "kind": "agent_down", "type": "problem", "title": "Alex agent is not running"}
    feed["items"] = [down]
    run(app)
    assert sent == []                                                       # the first look only notes
    draft = {"id": "draft:d1", "kind": "calendar_draft", "type": "needs", "title": "Calendar suggestion: Dentist"}
    widget = {"id": "widget-services", "kind": "widget", "type": "needs", "title": "Services: 1 down"}
    brain = {"id": "brain:x", "kind": "brain", "type": "update", "title": "Page"}
    history = {"id": "ai:1", "kind": "ai", "type": "update", "title": "AI computer back on"}
    feed["items"] = [down, draft, widget, brain, history]
    run(app)
    assert sorted(sent) == [("calendar_suggestions", "Calendar suggestion: Dentist"), ("widget:services", "Services: 1 down")]
    sent.clear()
    run(app)
    assert sent == []                                                       # not on every look
    feed["items"] = [draft, widget]                                         # the agent is back
    run(app)
    feed["items"] = [down, draft, widget]                                   # and down again
    run(app)
    assert sent == [("agent_problems", "Alex agent is not running")]
    kept = json.loads((app["push_store"].folder / "notify-watch.json").read_text())
    again = {"push_store": app["push_store"]}                               # a restart: nothing repeats
    assert set(kept["alerted"]["alex"]) == {"down:alex", "draft:d1", "widget-services"}
    sent.clear()
    run(again)
    assert sent == []


def test_a_widget_or_an_agent_alerts_at_most_once_in_half_an_hour(watch):
    app, feed, sent = watch
    t = 1_000_000
    run(app, now=t)                                                         # first look
    svc = {"id": "widget-services", "kind": "widget", "type": "needs", "title": "Services: 1 down"}
    feed["items"] = [svc]
    run(app, now=t + 60)
    feed["items"] = []                                                      # back up
    run(app, now=t + 120)
    feed["items"] = [svc]                                                   # down again, 3 minutes later
    run(app, now=t + 180)
    assert sent == [("widget:services", "Services: 1 down")]
    feed["items"] = []
    run(app, now=t + 60 + 1700)
    feed["items"] = [svc]                                                   # down again after the half hour
    run(app, now=t + 60 + 1801)
    assert len(sent) == 2
    # per agent, and kept across a restart
    a1 = {"id": "down:alex", "kind": "agent_down", "type": "problem", "agent": "alex", "title": "Alex agent is not running"}
    a2 = {"id": "down:alex:again", "kind": "agent_down", "type": "problem", "agent": "alex", "title": "Alex agent is still not running"}
    b1 = {"id": "down:house", "kind": "agent_down", "type": "problem", "agent": "house", "title": "House agent is not running"}
    feed["items"] = [svc, a1]
    run(app, now=t + 4000)
    restarted = {"push_store": app["push_store"]}
    feed["items"] = [svc, a1, a2, b1]
    run(restarted, now=t + 4100)
    assert [s[1] for s in sent[2:]] == ["Alex agent is not running", "House agent is not running"]
    # 7 Dec review: one held back by the cool-down alerts when it is over, if it is still there
    run(restarted, now=t + 4000 + 1700)
    assert len(sent) == 4
    run(restarted, now=t + 4000 + 1801)
    assert [s[1] for s in sent[4:]] == ["Alex agent is still not running"]
    run(restarted, now=t + 4000 + 1900)
    assert len(sent) == 5


def test_a_lasting_outage_that_starts_in_the_cool_down_alerts_when_it_is_over(watch):
    # 7 Dec review: it was marked as alerted and never alerted
    app, feed, sent = watch
    t = 1_000_000
    run(app, now=t)
    svc = {"id": "widget-services", "kind": "widget", "type": "needs", "title": "Services: 1 down"}
    feed["items"] = [svc]
    run(app, now=t + 60)
    feed["items"] = []
    run(app, now=t + 300)
    feed["items"] = [{**svc, "title": "Services: 2 down"}]                  # down again, and stays down
    for at in range(t + 600, t + 60 + 1800, 120):
        run(app, now=at)
    assert [s[1] for s in sent] == ["Services: 1 down"]
    run(app, now=t + 60 + 1801)
    assert [s[1] for s in sent] == ["Services: 1 down", "Services: 2 down"]


def test_a_birthday_waits_for_the_persons_morning(watch):
    app, feed, sent = watch
    run(app)
    bday = {"id": "birthday:birthdays/a:2026-12-01", "kind": "birthday", "type": "update", "title": "Today: Sam's birthday",
            "not_before": 1_000_000}
    feed["items"] = [bday]
    run(app, now=999_000)
    assert sent == []
    run(app, now=1_000_100)
    assert sent == [("birthdays", "Today: Sam's birthday")]
    run(app, now=1_000_200)
    assert len(sent) == 1


# ── the agent sets its own person's morning ──────────────────────────────────────────────────

class Db:
    def __init__(self):
        self.rows, self.audit = {}, []

    def get_user_settings(self, uid):
        return self.rows.get(uid)

    def update_user_settings(self, uid, **fields):
        self.rows.setdefault(uid, {}).update(fields)

    def get_user_by_username(self, name):
        return {"alex": {"id": "u1"}, "sam": {"id": "u2"}}.get(name)

    def write_audit_log(self, *a, **k):
        self.audit.append((a, k))


@pytest.fixture
def door(monkeypatch):
    db = Db()
    monkeypatch.setattr(d, "auth_db", db)
    monkeypatch.setattr(alert_text, "key", lambda env=None: b"test-key")
    defs = {"alex": {"owners": ["alex"]}, "house": {"owners": ["alex", "sam"]}}
    runtime = types.SimpleNamespace(defined=lambda: list(defs), load=lambda n: defs[n])
    monkeypatch.setattr(d.agent_chat, "runtime_of", lambda backend: runtime)

    def post(*bodies):
        async def go():
            app = web.Application()
            agent_prefs.register(app)
            out = []
            async with TestClient(TestServer(app)) as c:
                for b in bodies:
                    r = await c.post(agent_prefs.PATH, json=b)
                    out.append((r.status, await r.json()))
            return out
        return asyncio.run(go())
    return db, post


def test_an_agent_sets_only_its_own_persons_morning(door):
    db, post = door
    tok = lambda a: agent_prefs.token_for(a, key=b"test-key")
    out = post({"agent": "alex", "token": tok("alex")},
               {"agent": "alex", "token": tok("alex"), "time": "8:30"},
               {"agent": "alex", "token": tok("alex"), "time": "09:15", "which": "weekend"},
               {"agent": "alex", "token": tok("alex"), "time": "09:15", "which": "someday"},
               {"agent": "alex", "token": tok("alex"), "time": "25:00"},
               {"agent": "house", "token": tok("house"), "time": "06:00"},
               {"agent": "alex", "token": tok("house"), "time": "06:00"})
    assert out[0] == (200, {"weekdays": "07:00", "weekends": "07:00", "changed": False})
    assert out[1] == (200, {"weekdays": "08:30", "weekends": "08:30", "changed": True})       # both, unless told
    assert out[2] == (200, {"weekdays": "08:30", "weekends": "09:15", "changed": True})
    assert out[3][1]["changed"] is False and "weekday, weekend or both" in out[3][1]["tell"]
    assert out[4][0] == 200 and out[4][1]["changed"] is False and "HH:MM" in out[4][1]["tell"]
    assert out[5][0] == 403                                                 # a shared agent sets nobody's
    assert out[6][0] == 403                                                 # another agent's token
    prefs = d.prefs_of("u1")
    assert (prefs["morning_time"], prefs["morning_time_weekend"]) == ("08:30", "09:15") and "u2" not in db.rows
    assert db.audit[0][1]["metadata"] == {"agent": "alex", "which": "both", "from": {"weekdays": "07:00", "weekends": "07:00"},
                                          "to": {"weekdays": "08:30", "weekends": "08:30"}}


def test_only_one_persons_own_agent_has_the_tool():
    assert agent_prefs.uses_prefs({"owners": ["alex"]})
    assert not agent_prefs.uses_prefs({"owners": ["alex", "sam"]})
    assert not agent_prefs.uses_prefs({"owners": []}) and not agent_prefs.uses_prefs({"owners": ["alex"], "sandbox": False})


def test_a_calendar_write_forgets_everyones_calendar_notifications():
    """2 Dec: a suggestion discarded on the Calendar stayed in Notifications (and on the bell) until tapped."""
    from gateway.dashboard_api import _calendar_changed
    app = {"calendar_cache": {"alex": 1}, "notify_calendar_cache": {"alex": (0, [{"id": "cal-draft-1"}]), "sam": (0, [])}}
    _calendar_changed(app)
    assert app["calendar_cache"] == {} and app["notify_calendar_cache"] == {}


def test_each_round_also_looks_at_the_background_widgets(watch):
    app, _feed, _sent = watch
    rounds = []

    class Widgets:
        async def check_in_background(self):
            rounds.append(1)
            raise RuntimeError("never stops the watch")
    app["widgets"] = Widgets()
    run(app)
    run(app)
    assert len(rounds) == 2


# ── a draft's alert taken back (14 Dec) ──────────────────────────────────────────────────────

class Devices(Store):
    def __init__(self, folder, endpoints):
        self.folder, self.endpoints = folder, endpoints

    def devices(self, username):
        return [{"pushkey": f"k{i}"} for i in range(len(self.endpoints))]

    def get(self, pushkey):
        return {"endpoint": self.endpoints[int(pushkey[1:])], "p256dh": "x", "auth": "y"}

    def vapid_key(self):
        return "key"


def test_a_drafts_alert_is_taken_back_once_it_no_longer_waits(watch, monkeypatch):
    app, feed, sent = watch
    app["push_store"] = Devices(app["push_store"].folder, ["https://fcm.googleapis.com/fcm/send/a",
                                                           "https://web.push.apple.com/b"])
    app["push_session"] = object()
    cleared = []

    async def send(session, sub, message, key):
        cleared.append((sub["endpoint"], message))
        return 201
    monkeypatch.setattr(push, "send", send)
    run(app)                                                                # the first look only notes
    draft = {"id": "maildraft:k1", "kind": "mail_draft", "type": "needs", "title": "A reply to Sam is ready to send"}
    feed["items"] = [draft]
    app["mail_drafts_answered"] = {"alex": True}
    run(app)
    assert sent == [("mail_drafts", "A reply to Sam is ready to send")] and cleared == []
    feed["items"] = []
    app["mail_drafts_answered"] = {"alex": False}                           # the mail service did not answer: kept
    run(app)
    assert cleared == []
    app["mail_drafts_answered"] = {"alex": True}                            # it answered: the draft no longer waits
    run(app)
    # Only to the phone that is not Apple's (WebKit ends a subscription whose pushes show nothing); once.
    assert cleared == [("https://fcm.googleapis.com/fcm/send/a", {"clear": "n-maildraft:k1"})]
    run(app)
    assert len(cleared) == 1
    # Only alerts that reached a phone are taken back: one noted at the first look never is.
    assert asyncio.run(nw.withdraw(app, "alex", ["maildraft:never"])) == 0


def test_withdraw_right_away_for_a_draft_found_gone(watch, monkeypatch):
    app, feed, sent = watch
    app["push_store"] = Devices(app["push_store"].folder, ["https://fcm.googleapis.com/fcm/send/a"])
    app["push_session"] = object()
    cleared = []

    async def send(session, sub, message, key):
        cleared.append(message)
        return 201
    monkeypatch.setattr(push, "send", send)
    run(app)
    feed["items"] = [{"id": "maildraft:k2:failed", "kind": "mail_not_sent", "type": "problem", "title": "Not sent"}]
    run(app)
    assert asyncio.run(nw.withdraw(app, "alex", ["maildraft:k2", "maildraft:k2:failed"])) == 1
    assert cleared == [{"clear": "n-maildraft:k2:failed"}]
    kept = json.loads((app["push_store"].folder / "notify-watch.json").read_text())
    assert "alex" not in kept.get("pushed", {})


def test_the_ai_computer_off_alerts_once_it_has_been_off_a_while_and_once_a_day(watch):
    # 16 Dec: it is often off on purpose. Its live line alerts only once it asks to (dashboard_api.AI_OFF_ALERT_S),
    # and the day is its cool-down: a second long outage the same day says nothing, the next day's may.
    app, feed, sent = watch
    t = 1_000_000
    run(app, now=t)                                                         # first look
    off = lambda ts, alert, day: {"id": f"ai:{ts}", "kind": "ai", "type": "problem", "up": False, "ts": ts,
                                  "title": "AI computer is off", "alert": alert, "alert_key": f"ai-off:{day}"}
    feed["items"] = [off(t, False, "d1")]
    run(app, now=t + 60)
    assert sent == []                                                       # off a moment: nothing
    feed["items"] = [off(t, True, "d1")]
    run(app, now=t + 1900)
    assert sent == [("agent_problems", "AI computer is off")]
    feed["items"] = []                                                      # back on, then off again for long
    run(app, now=t + 4000)
    feed["items"] = [off(t + 5000, True, "d1")]
    run(app, now=t + 7000)
    run(app, now=t + 30000)
    assert len(sent) == 1                                                   # once that day
    feed["items"] = [off(t + 5000, True, "d2")]                             # still off the next day
    run(app, now=t + 90000)
    assert len(sent) == 2
    day = {"id": "ai-day:d2", "kind": "ai", "type": "update", "up": True, "title": "AI computer was off 3 times"}
    assert nw.watched(day) is None                                          # the day's line never alerts


def test_every_kind_of_alert_is_taken_back_once_it_is_over(watch, monkeypatch):
    """18 Dec: not only drafts. A suggestion answered, a problem gone: the alert leaves the phone."""
    app, feed, sent = watch
    app["push_store"] = Devices(app["push_store"].folder, ["https://fcm.googleapis.com/fcm/send/a"])
    app["push_session"] = object()
    cleared = []

    async def send(session, sub, message, key):
        cleared.append(message)
        return 201
    monkeypatch.setattr(push, "send", send)
    run(app)
    draft = {"id": "draft:d1", "kind": "calendar_draft", "type": "needs", "title": "Calendar suggestion: Dentist"}
    down = {"id": "down:alex", "kind": "agent_down", "type": "problem", "title": "Alex agent is not running"}
    feed["items"] = [draft, down]
    app["calendar_answered"] = {"alex": {"draft:": True, "birthday:": True}}
    run(app)
    assert len(sent) == 2 and cleared == []
    feed["items"] = [down]
    app["calendar_answered"] = {"alex": {}}                                 # the calendar did not answer: kept
    run(app)
    assert cleared == []
    app["calendar_answered"] = {"alex": {"draft:": True, "birthday:": True}}   # it did: the suggestion is answered
    run(app)
    assert cleared == [{"clear": "n-draft:d1"}]
    feed["items"] = []                                                      # the agent is back
    run(app)
    assert cleared == [{"clear": "n-draft:d1"}, {"clear": "n-down:alex"}]
    run(app)
    assert len(cleared) == 2


def test_looking_at_notifications_takes_back_every_alert_on_every_phone(tmp_path, monkeypatch):
    from gateway import notify_prefs
    monkeypatch.setattr(notify_prefs, "wants_push", lambda username, group: True)
    monkeypatch.setattr(push, "alerts_private", lambda username: False)
    app = {"push_store": Devices(tmp_path, ["https://fcm.googleapis.com/fcm/send/a", "https://web.push.apple.com/b"]),
           "push_session": object(), "push_folder": str(tmp_path)}
    out = []

    async def send(session, sub, message, key):
        out.append((sub["endpoint"][8:11], message.get("clear") or message.get("room")))
        return 201
    monkeypatch.setattr(push, "send", send)

    first = []

    async def go():
        await push.send_to(app, "alex", "requests", {"title": "A", "room": "homelab-r1"})
        await push.send_to(app, "alex", "timers", {"title": "B", "room": "timer-t1"})
        await push.send_to(app, "kim", "requests", {"title": "A", "room": "homelab-r1"})
        out.clear()
        again = {**app}                                                     # a restart: what is out is remembered
        again.pop("push_shown")
        assert await push.take_back(again, None, ["homelab-r1"]) == 2       # answered: off every approver's phone
        assert await push.take_back(again, "alex") == 1                     # looked at: the rest of theirs
        assert await push.take_back(again, "alex") == 0
        first.extend(out)
        app.pop("push_shown")                                               # as the file has it now: none out
        for n in range(30):                                                 # many out: few pushes take them back
            await push.send_to(app, "alex", "requests", {"title": "A", "room": f"homelab-x{n}"})
        out.clear()
        assert await push.take_back(app, "alex") == 2 and [len(c) for _, c in out] == [25, 5]
        out.clear()
    asyncio.run(go())
    # Never to Apple's push service (a push that shows nothing ends the subscription there).
    assert first == [("fcm", "homelab-r1"), ("fcm", "homelab-r1"), ("fcm", "timer-t1")]
    assert json.loads((tmp_path / "push-shown.json").read_text()) == {}


# ── seen where it is (22 Dec): the screen an alert leads to takes it back ───────────────────────────────────────

def test_which_screen_an_alert_leads_to():
    same = push.same_screen
    assert same("#/settings/health", "#/settings/health") and same("#/settings/health", "#/settings/health/")
    assert same("#/calendar/day/2030-01-02", "#/calendar/day/2030-01-02?from=home")       # the page's own extras do not matter
    assert same("#/brain/kim/topics/a%20page.md", "#/brain/kim/topics/a page.md")
    assert same("#/models/manage?at=pc", "#/models/manage?at=pc")
    assert not same("#/models/manage?at=pc", "#/models/manage") and not same("#/models/manage?at=pc", "#/models/manage?at=fixes")
    assert not same("#/settings/health", "#/settings") and not same("#/settings", "#/settings/health")
    assert not same("#/noticeboard", "#/noticeboard") and not same("", "") and not same("https://example.org/", "https://example.org/")


def test_opening_the_screen_an_alert_leads_to_takes_only_that_one_back(tmp_path, monkeypatch):
    from gateway import notify_prefs, dashboard_api
    monkeypatch.setattr(notify_prefs, "wants_push", lambda username, group: True)
    monkeypatch.setattr(push, "alerts_private", lambda username: False)
    app = {"push_store": Devices(tmp_path, ["https://fcm.googleapis.com/fcm/send/a"]), "push_session": object(), "push_folder": str(tmp_path)}
    out = []

    async def send(session, sub, message, key):
        out.append(message.get("clear") or message.get("room"))
        return 201
    monkeypatch.setattr(push, "send", send)
    monkeypatch.setattr(dashboard_api, "_user", lambda request: {"id": "1", "username": "alex"})

    class Asked:
        can_read_body = True

        def __init__(self, app, body):
            self.app, self.body = app, body

        async def json(self):
            return self.body

    async def go():
        await push.send_to(app, "alex", "problems", {"title": "A", "room": "logos-health", "link": "#/settings/health"})
        await push.send_to(app, "alex", "calendar", {"title": "B", "room": "cal-1", "link": "#/calendar/day/2030-01-02"})
        await push.send_to(app, "kim", "problems", {"title": "A", "room": "logos-health", "link": "#/settings/health"})
        out.clear()
        again = {**app}                                                     # a restart: where each leads is remembered
        again.pop("push_shown"); again.pop("push_links")
        assert push.tags_at(again, "alex", "#/settings/health") == ["logos-health"]
        looked = lambda at: push.handle_looked(Asked(again, {"at": at}))
        assert json.loads((await looked("#/home")).body) == {"taken_back": 0} and out == []           # nothing leads there: nothing sent
        assert json.loads((await looked("#/settings/health")).body) == {"taken_back": 1} and out == ["logos-health"]
        assert json.loads((await looked("#/settings/health")).body) == {"taken_back": 0}              # once
        assert json.loads((await looked(7)).body) == {"taken_back": 0}
        assert again["push_shown"] == {"alex": ["cal-1"], "kim": ["logos-health"]}                   # the other person's stays
        kept = json.loads((tmp_path / "push-shown.json").read_text())
        assert kept[push.LINKS_KEY] == {"alex": {"cal-1": "#/calendar/day/2030-01-02"}, "kim": {"logos-health": "#/settings/health"}}
        # read one by one elsewhere: its alert goes, and nothing is sent for one that has none out
        out.clear()
        assert await push.take_back_noted(again, "alex", ["n-none", "cal-1"]) == 1 and out == ["cal-1"]
        assert await push.take_back_noted(again, "alex", ["n-none"]) == 0 and out == ["cal-1"]
        assert push.LINKS_KEY not in json.loads((tmp_path / "push-shown.json").read_text()) or "alex" not in json.loads((tmp_path / "push-shown.json").read_text())[push.LINKS_KEY]
    asyncio.run(go())


def test_where_the_alerts_still_out_lead(tmp_path):
    app = {"push_folder": str(tmp_path)}
    push._note_shown(app, "alex", "a", "#/settings/health")
    push._note_shown(app, "alex", "b", "#/settings/health")
    push._note_shown(app, "alex", "c", "")
    assert push.links_out(app, "alex") == ["#/settings/health"] and push.links_out(app, "kim") == [] and push.links_out({}, "alex") == []
