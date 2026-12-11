"""The model PC's watcher going quiet: when Logos tells whoever manages it (gateway/model_pc_watch.py)."""
import asyncio

from gateway import model_pc_watch as w

NOW = 100000.0
QUIET_AT = NOW - w.SILENT_AFTER - 1


def test_silent_with_the_model_server_answering_alerts_once():
    say, told = w.decide(False, QUIET_AT, False, NOW)
    assert (say, told) == ("lost", True)
    assert w.decide(told, QUIET_AT, False, NOW + 60) == (None, True)         # still silent: nothing more


def test_it_reports_again_after_an_alert_says_so_once():
    say, told = w.decide(True, NOW - 20, False, NOW)
    assert (say, told) == ("back", False)
    assert w.decide(told, NOW - 20, False, NOW + 60) == (None, False)


def test_a_short_silence_or_an_unalerted_return_says_nothing():
    assert w.decide(False, NOW - w.SILENT_AFTER + 10, False, NOW) == (None, False)
    assert w.decide(False, NOW - 20, False, NOW) == (None, False)


def test_never_reported_says_nothing():
    assert w.decide(False, None, False, NOW) == (None, False)
    assert w.decide(False, 0, False, NOW) == (None, False)


def test_a_pc_that_is_off_says_nothing_and_not_knowing_waits():
    assert w.decide(False, QUIET_AT, True, NOW) == (None, False)
    assert w.decide(False, QUIET_AT, None, NOW) == (None, False)


def test_check_once_sends_to_admins_and_keeps_the_state(tmp_path, monkeypatch):
    from gateway import model_pc, push
    sent = []

    async def send_to(app, username, group, message):
        sent.append((username, group, message["body"]))
        return 1
    seen = {"at": QUIET_AT}
    monkeypatch.setattr(push, "send_to", send_to)
    monkeypatch.setattr(model_pc, "view", lambda path=None, now=None, need=None: {"linked": True, "seen_at": seen["at"]})
    monkeypatch.setattr(w, "admin_usernames", lambda: ["alex"])

    async def off(app):
        return False
    monkeypatch.setattr(w, "_server_off", off)

    class Store:
        folder = tmp_path
    app = {"push_store": Store()}
    assert asyncio.run(w.check_once(app, NOW)) == 1
    assert asyncio.run(w.check_once(app, NOW + 60)) == 0
    seen["at"] = NOW + 100
    assert asyncio.run(w.check_once(app, NOW + 120)) == 1
    assert [s[2] for s in sent] == [w.LOST, w.BACK]
    assert all(s[:2] == ("alex", "model_pc") for s in sent)
    assert asyncio.run(w.check_once(app, NOW + 180)) == 0


def test_the_kind_is_for_model_admins_and_alerts_by_default():
    from gateway import notify_prefs as np
    assert np.GROUP["model_pc"]["admin"] == "models" and np.level({}, "model_pc") == "alert"
