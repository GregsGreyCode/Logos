"""One agent's own use of the model, for its Activity page (gateway/agent_use.py)."""
from gateway import agent_use as au

NOW = 1_800_000_000
DAY = 86400


def row(t, a="Finn", w="person", **kw):
    return {"t": t, "w": w, "a": a, **kw}


def test_only_this_agents_requests_count_by_either_of_its_names_and_never_a_tests():
    rows = [row(NOW - 100, q=2.0, f=1.0, s=11.0, p=30000, c=200),
            row(NOW - 95, q=2.0, f=1.0, s=11.0, p=30000, c=200),
            row(NOW - 90, a="greg", q=4.0, f=3.0, s=13.0, p=50000, c=400),
            row(NOW - 80, a="Mira", q=60.0, f=9.0, s=30.0, p=90000, c=900),
            row(NOW - 70, w="test", q=99.0, f=9.0, s=30.0, p=1, c=900)]
    out = au.of({"rows": rows}, ("greg", "Finn"), NOW - DAY, NOW - 2 * DAY, NOW, window=100000)
    n = out["now"]
    assert n["requests"] == 3 and n["wait"] == 2.7 and n["wait_max"] == 4.0
    assert (n["tok_in"], n["tok_out"]) == (110000, 800)
    assert n["first_p50"] == 3.0 and n["first_p90"] == 7.0          # waited + first word
    assert n["tps"] == 20.0                                           # 200 tokens in the 10 s after the first word
    assert (n["fill_p50"], n["fill_max"]) == (30, 50) and out["window"] == 100000


def test_a_request_that_failed_is_counted_but_gives_no_times():
    rows = [row(NOW - 50, st="model_off"), row(NOW - 40, q=1.0, f=1.0, s=5.0, p=10, c=40)]
    n = au.of({"rows": rows}, ("Finn",), NOW - DAY, NOW - 2 * DAY, NOW)["now"]
    assert (n["requests"], n["failed"], n["wait"]) == (2, 1, 1.0)
    assert n["fill_max"] is None                                      # the window is not known


def test_the_period_before_is_given_only_when_the_rows_reach_back_to_its_start():
    rows = [row(NOW - 1.5 * DAY, q=8.0, f=1.0, s=5.0, p=10, c=40), row(NOW - 10, q=2.0, f=1.0, s=5.0, p=10, c=40)]
    assert au.of({"rows": rows}, ("Finn",), NOW - DAY, NOW - 2 * DAY, NOW)["before"] is None
    rows.append(row(NOW - 3 * DAY, a="Mira"))
    out = au.of({"rows": rows}, ("Finn",), NOW - DAY, NOW - 2 * DAY, NOW)
    assert out["before"]["wait"] == 8.0 and out["now"]["wait"] == 2.0


def test_nothing_kept_is_all_empty():
    out = au.of({}, ("Finn",), NOW - DAY, NOW - 2 * DAY, NOW, window=1000)
    assert out["before"] is None and out["now"]["requests"] == 0
    assert all(out["now"][k] is None for k in ("wait", "wait_max", "first_p50", "first_p90", "tps", "fill_p50", "fill_max"))
