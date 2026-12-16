"""Notifications (21 Nov): the AI computer's on/off record, and what you have seen, per person."""
import json
import types

from gateway import dashboard_api as d


def fake_app(tmp_path):
    runtime = types.SimpleNamespace(env={"HOME": str(tmp_path)})
    app = {"sandbox_backend": object()}
    return app, runtime


def test_ai_record_keeps_changes_only_and_survives_a_restart(tmp_path, monkeypatch):
    app, runtime = fake_app(tmp_path)
    monkeypatch.setattr(d.agent_chat, "runtime_of", lambda backend: runtime)
    d.note_ai(app, True)                     # the first look is not a change
    assert d.ai_events(app) == []
    d.note_ai(app, True)
    d.note_ai(app, False)
    d.note_ai(app, False)
    d.note_ai(app, True)
    assert [e["up"] for e in d.ai_events(app)] == [False, True]
    saved = json.loads((tmp_path / ".config" / "logos" / "ai-events.json").read_text())
    assert [e["up"] for e in saved] == [False, True]
    again = {"sandbox_backend": object()}     # a restart: read back, and a first look that matches adds nothing
    d.note_ai(again, True)
    assert [e["up"] for e in d.ai_events(again)] == [False, True]
    d.note_ai(again, False)
    assert [e["up"] for e in d.ai_events(again)] == [False, True, False]


def test_seen_until_lives_beside_the_settings(monkeypatch):
    rows = {"u1": {"ui_prefs": json.dumps({"motion": "calm"})}}
    db = types.SimpleNamespace(get_user_settings=lambda uid: rows.get(uid),
                               update_user_settings=lambda uid, ui_prefs: rows.__setitem__(uid, {"ui_prefs": ui_prefs}))
    monkeypatch.setattr(d, "auth_db", db)
    assert d._seen_until("u1") == 0.0
    d._set_seen_until("u1", 1234.5)
    assert d._seen_until("u1") == 1234.5
    assert json.loads(rows["u1"]["ui_prefs"])["motion"] == "calm"      # the settings are kept
    assert d.prefs_of("u1") == {"motion": "calm"}                      # and seen_until is not one of them


# ── 16 Dec: the AI computer's off periods, one line a day ────────────────────────────────────

def test_the_ai_computer_off_is_one_line_a_day():
    import datetime as dt
    utc = dt.timezone.utc
    day0 = dt.datetime(2026, 12, 14, tzinfo=utc).timestamp()
    h = 3600
    ev = lambda ts, up: {"ts": ts, "up": up}
    events = [ev(day0 + 8 * h, False), ev(day0 + 9 * h, True),                     # Monday: 3 outages, 5.2 h
              ev(day0 + 12 * h, False), ev(day0 + 16 * h, True),
              ev(day0 + 20 * h, False), ev(day0 + 20 * h + 720, True),
              ev(day0 + 30 * h, False), ev(day0 + 30 * h + 180, True)]             # Tuesday: one, 3 min
    now = day0 + 40 * h
    items = d.ai_items(events, now, now - 7 * 86400, utc)
    assert [(i["id"], i["type"], i["title"], i["text"]) for i in items] == [
        ("ai-day:2026-12-14", "update", "AI computer was off 3 times", "5.2 h in all"),
        ("ai-day:2026-12-15", "update", "AI computer was off", "06:00–06:03 (3 min)")]
    monday = items[0]
    assert monday["spans"] == [[day0 + 8 * h, day0 + 9 * h], [day0 + 12 * h, day0 + 16 * h], [day0 + 20 * h, day0 + 20 * h + 720]]
    assert monday["ts"] == day0 + 20 * h + 720 and monday["off_s"] == 5 * h + 720 and monday["up"] is True
    # another outage the same day: the same line, updated in place
    more = d.ai_items(events + [ev(day0 + 34 * h, False), ev(day0 + 35 * h, True)], now, now - 7 * 86400, utc)
    assert [i["id"] for i in more] == ["ai-day:2026-12-14", "ai-day:2026-12-15"]
    assert more[1]["title"] == "AI computer was off 2 times" and more[1]["text"] == "1.1 h in all"


def test_the_ai_computer_still_off_is_one_live_line_that_asks_for_an_alert_late():
    import datetime as dt
    utc = dt.timezone.utc
    t = dt.datetime(2026, 12, 14, 18, tzinfo=utc).timestamp()
    events = [{"ts": t - 7200, "up": False}, {"ts": t - 3600, "up": True}, {"ts": t, "up": False}]
    (day, live) = d.ai_items(events, t + 60, t - 7 * 86400, utc)
    assert day["id"] == "ai-day:2026-12-14"
    assert (live["id"], live["type"], live["up"], live["alert"]) == (f"ai:{int(t)}", "problem", False, False)
    assert live["alert_key"] == "ai-off:2026-12-14"
    (_, live) = d.ai_items(events, t + d.AI_OFF_ALERT_S, t - 7 * 86400, utc)
    assert live["alert"] is True
    from gateway import notify_watch as nw
    assert nw.watched(live) == "agent_problems" and nw.cooldown_key(live, "agent_problems") == "ai-off:2026-12-14"


def test_the_ai_record_may_start_with_a_return_and_old_spans_drop_out():
    import datetime as dt
    utc = dt.timezone.utc
    t = dt.datetime(2026, 12, 14, 12, tzinfo=utc).timestamp()
    events = [{"ts": t - 9 * 86400, "up": True}, {"ts": t - 9 * 86400 + 60, "up": False}, {"ts": t - 8 * 86400, "up": True},
              {"ts": t, "up": False}, {"ts": t + 60, "up": True}]
    assert [i["id"] for i in d.ai_items(events, t + 120, t - 7 * 86400, utc)] == ["ai-day:2026-12-14"]
    assert d.ai_items([], t, t - 7 * 86400, utc) == []
