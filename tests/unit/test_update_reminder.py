"""The reminder in Notifications that an update is ready (gateway/updates.reminder)."""
import asyncio

from gateway import updates


def run(app, plan, monkeypatch):
    calls = []

    def fake():
        calls.append(1)
        return plan
    monkeypatch.setattr(updates, "check_plan", fake)

    async def go():
        first = updates.reminder(app)                    # nothing known yet: checks in the background
        await asyncio.sleep(0.05)
        return first, updates.reminder(app), calls
    return asyncio.run(go())


def test_ready_update_is_a_needs_item_linking_to_updates(monkeypatch):
    app = {}
    plan = {"commits": [{"sha": "abc1234", "subject": "Lights brightness"}, {"sha": "def5678", "subject": "x"}]}
    first, second, calls = run(app, plan, monkeypatch)
    assert first is None and len(calls) == 1               # never waits on the check
    assert second["type"] == "needs" and second["link"] == "#/settings/updates"
    assert second["id"] == "logos-update:abc1234" and "2 changes" in second["text"] and "Lights brightness" in second["text"]


def test_nothing_when_up_to_date_or_refused(monkeypatch):
    assert run({}, {"commits": []}, monkeypatch)[1] is None
    assert run({}, {"refused": "local changes", "commits": [{"sha": "a"}]}, monkeypatch)[1] is None


def test_an_update_is_counted_in_changes(monkeypatch):
    calls = []

    class R:
        def __init__(self, out, rc=0):
            self.stdout, self.returncode = out, rc

    def run(argv, timeout=60):
        calls.append(argv[-1])
        return R({"aaaaaaa..bbbbbbb": "3\n", "bbbbbbb..aaaaaaa": "0\n", "bbbbbbb..ccccccc": "0\n", "ccccccc..bbbbbbb": "2\n"}.get(argv[-1], ""),
                 0 if ".." in argv[-1] and "ddddddd" not in argv[-1] else 1)
    monkeypatch.setattr(updates, "_run", run)
    monkeypatch.setattr(updates, "_COUNTS", {})
    assert updates.count_changes("aaaaaaa", "bbbbbbb") == 3
    assert updates.count_changes("aaaaaaa", "bbbbbbb") == 3 and calls == ["aaaaaaa..bbbbbbb"]      # remembered
    assert updates.count_changes("bbbbbbb", "bbbbbbb") == 0
    assert updates.count_changes("bbbbbbb", "ccccccc") == -2                # going back two changes
    assert updates.count_changes("ddddddd", "aaaaaaa") is None              # git cannot say
    assert updates.count_changes("not a commit; rm", "aaaaaaa") is None
    rows = updates.with_counts([{"before": "aaaaaaa", "after": "bbbbbbb"}, {"state": "done"}])
    assert rows[0]["changes"] == 3 and "changes" not in rows[1]
    assert updates.with_counts(None) is None
