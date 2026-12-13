

def test_the_queue_cut_down_to_one_agent_says_nothing_of_the_others():
    """9 Dec, an agent's Activity page: its own requests, and only how many are ahead of it."""
    from gateway import dashboard_api
    q = {"known": True, "off": False, "names": True, "can_stop": True,
         "running": [{"agent": "Luna", "who": "person", "seconds": 40}],
         "waiting": [{"agent": "Home", "who": "scheduled", "seconds": 9}, {"agent": "Juno", "who": "person", "seconds": 3}],
         "recent": [{"agent": "Juno", "who": "person", "seconds": 20}, {"agent": "Luna", "who": "person", "seconds": 5}]}
    out = dashboard_api.queue_of_agent(q, {"juno", "Juno"})
    assert out["running"] == [] and [r["agent"] for r in out["waiting"]] == ["Juno"] and len(out["recent"]) == 1
    assert out["ahead"] == 2 and out["can_stop"] is False and "Luna" not in str(out) and "Home" not in str(out)
    assert dashboard_api.queue_of_agent({"known": False}, {"juno"}) == {"known": False}
