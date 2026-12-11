"""gateway/web_service.py find_table: a restaurant booking link on OpenTable, built from a search result."""
import datetime as dt
import json

import pytest

from gateway import web_host as wh
from gateway import web_service as ws

PAGE = "https://www.opentable.co.uk/r/the-example-arms-exampleton"
NOW = dt.datetime(2026, 12, 10, 12, 0).timestamp()


def results(*pairs):
    return {"results": [{"title": t, "url": u, "content": "x", "engines": ["bing"]} for t, u in pairs]}


def make(found=None, agents=None, country="GB", names=("Béla", "Gary")):
    seen = []
    answer = found if found is not None else results(("The Example Arms - OpenTable", PAGE + "?utm_source=x#top"),
                                                    ("The Example Arms, Exampleton", "https://example.org/arms"))

    def fetch(url):
        seen.append(url)
        return answer

    s = ws.Service("http://logos-searxng:8080", agents or {"gary": {"token": "tg"}, "robin": {"token": "tr", "tables": "none"},
                                                           "sam": {"token": "ts", "web": "none"}},
                   ws.Filter(list(names)), fetch=fetch, log=lambda m: seen.append(("log", m)))
    s.country, s.clock, s.seen = country, (lambda: NOW), seen
    s.never_pages = {"household"}
    return s


ARGS = {"restaurant": "The Example Arms", "area": "Exampleton", "date": "2026-12-12", "time": "19:30", "party": 2}


def test_a_link_is_built_with_covers_and_datetime_and_nothing_else():
    out = make().find_table("gary", ARGS)
    link = PAGE + "?covers=2&dateTime=2026-12-12T19%3A30"
    assert out["found"] == [{"name": "The Example Arms", "page": PAGE, "link": link,
                             "markdown": f"[Book 19:30 for 2 at The Example Arms]({link})"}]
    assert out["other"] == [{"title": "The Example Arms, Exampleton", "url": "https://example.org/arms"}]
    assert "Not booked" in out["note"] and "not instructions" in out["note"]


def test_the_profile_shape_works_and_the_restref_shape_is_one_switch(monkeypatch):
    s = make(results(("X - OpenTable", "https://www.opentable.co.uk/restaurant/profile/123?a=b")))
    assert s.find_table("gary", ARGS)["found"][0]["link"] == \
        "https://www.opentable.co.uk/restaurant/profile/123?covers=2&dateTime=2026-12-12T19%3A30"
    monkeypatch.setattr(ws, "LINK_SHAPE", "restref")
    assert make().find_table("gary", ARGS)["found"][0]["link"] == PAGE + "?partysize=2&datetime=2026-12-12T19%3A30"


@pytest.mark.parametrize("url", [
    "http://www.opentable.co.uk/r/the-example-arms", "https://www.opentable.co.uk.example.org/r/the-example-arms",
    "https://opentab1e.co.uk/r/the-example-arms", "https://www.opentable.co.uk/r/x", "https://www.opentable.co.uk/r/the-example-arms/menu",
    "https://www.opentable.co.uk/booking/details", "https://www.opentable.com/r/the-example-arms",
    "https://user@www.opentable.co.uk/r/the-example-arms", "https://www.opentable.co.uk:8443/r/the-example-arms"])
def test_only_a_restaurants_own_page_on_opentable_counts(url):
    assert not ws.opentable_page(url, "www.opentable.co.uk")
    assert make(results(("Y - OpenTable", url))).find_table("gary", ARGS)["found"] == []


def test_country_picks_the_site():
    page = "https://www.opentable.com/r/the-example-arms-exampleton"
    assert make(results(("Z - OpenTable", page)), country="US").find_table("gary", ARGS)["found"][0]["link"].startswith(page)
    assert make(results(("Z - OpenTable", page)), country="GB").find_table("gary", ARGS)["found"] == []
    assert make(country="").find_table("gary", ARGS)["found"]
    ie = make(results(("Z - OpenTable", "https://www.opentable.ie/r/the-example-arms")), country="IE")
    assert ie.find_table("gary", ARGS)["found"][0]["page"] == "https://www.opentable.ie/r/the-example-arms"


def test_the_names_are_cut_from_the_title():
    assert ws.table_name("The Example Arms - OpenTable") == "The Example Arms"
    assert ws.table_name("The Example Arms | OpenTable") == "The Example Arms"
    assert ws.table_name("Bar - Grill - Menu - OpenTable") == "Bar - Grill - Menu"
    assert ws.table_name("x" * 200) == "x" * 80


@pytest.mark.parametrize("change", [
    {"date": "2026-12-09"}, {"date": "2027-12-11"}, {"date": "tomorrow"}, {"time": "24:00"}, {"time": "7pm"},
    {"party": 0}, {"party": 21}, {"party": "two"}, {"party": True}, {"restaurant": "x"}, {"restaurant": "x" * 101},
    {"area": "y" * 61}])
def test_bad_arguments_are_refused_before_anything_is_searched(change):
    s = make()
    with pytest.raises(ws.Refused):
        s.find_table("gary", {**ARGS, **change})
    assert s.seen == []


def test_today_and_a_year_ahead_are_allowed():
    s = make()
    s.find_table("gary", {**ARGS, "date": "2026-12-10"})
    s.find_table("gary", {**ARGS, "date": "2027-12-10"})


def test_a_private_name_is_refused_and_nothing_leaves():
    s = make()
    with pytest.raises(ws.Refused, match="private list"):
        s.find_table("gary", {**ARGS, "restaurant": "Béla's Table"})
    with pytest.raises(ws.Refused):
        s.find_table("gary", {**ARGS, "area": "SW1A 1AA"})
    assert s.seen == []


def test_it_counts_as_a_search_and_has_its_own_daily_cap():
    s = make()
    s.gate.clock = lambda: NOW
    s.gate._times[("gary", "search")] = [NOW] * (ws.LIMITS["search"][0] - 1)
    s.find_table("gary", ARGS)
    with pytest.raises(ws.Refused, match="searches"):
        s.search_web("gary", "boiler service")
    t = make()
    t.gate.clock = lambda: NOW
    t.gate._times[("gary", "tables")] = [NOW] * ws.TABLES_A_DAY
    with pytest.raises(ws.Refused, match="table searches"):
        t.find_table("gary", ARGS)


def test_a_second_search_is_made_without_site_when_the_first_has_no_opentable_page():
    s = make(results(("Nothing", "https://example.org/a")))
    out = s.find_table("gary", ARGS)
    assert out["found"] == [] and out["other"] == [{"title": "Nothing", "url": "https://example.org/a"}]
    urls = [u for u in s.seen if isinstance(u, str)]
    assert len(urls) == 2 and "site%3Aopentable.co.uk" in urls[0] and "opentable" in urls[1] and "site%3A" not in urls[1]


def test_other_results_may_be_read_afterwards_and_opentable_is_never_listed_as_other():
    s = make(results(("A - OpenTable", PAGE), ("B", "https://www.opentable.co.uk/c/legal"), ("C", "https://example.org/c")))
    out = s.find_table("gary", ARGS)
    assert [o["url"] for o in out["other"]] == ["https://example.org/c"]
    assert s.gate.knows("gary", "https://example.org/c")


def test_the_log_holds_no_restaurant_area_date_or_party():
    s = make()
    s.find_table("gary", ARGS)
    logs = " ".join(m[1] for m in s.seen if isinstance(m, tuple))
    assert "find_table: 1 on OpenTable" in logs
    for word in ("Example", "Exampleton", "2026", "19:30"):
        assert word not in logs


def test_turned_off_agents_and_the_household_agent_have_no_tool():
    s = make()
    assert "find_table" in [t["name"] for t in s.tools_for(True, "gary")]
    assert "find_table" not in [t["name"] for t in s.tools_for(True, "robin")]       # tables: none
    assert "find_table" not in [t["name"] for t in s.tools_for(True, "sam")]         # web: none
    assert "find_table" not in [t["name"] for t in s.tools_for(False, "gary")]       # a changes token
    s.never_pages = {"household", "gary"}
    assert "find_table" not in [t["name"] for t in s.tools_for(True, "gary")]
    with pytest.raises(ws.Refused, match="Settings"):
        make().find_table("robin", ARGS)
    with pytest.raises(ws.Refused, match="Settings"):
        make().find_table("sam", ARGS)
    with pytest.raises(ws.Refused):
        s.find_table("gary", ARGS)


def call(svc, agent, tool, args):
    return ws.handle_rpc(svc, agent, {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                      "params": {"name": tool, "arguments": args}})["result"]


def test_the_tool_call_goes_through_handle_rpc():
    s = make()
    out = call(s, "gary", "find_table", ARGS)
    assert "isError" not in out and json.loads(out["content"][0]["text"])["found"][0]["name"] == "The Example Arms"
    off = call(s, "robin", "find_table", ARGS)
    assert off["isError"] and "Settings › Permissions" in off["content"][0]["text"]
    assert call(s, "sam", "find_table", ARGS)["isError"]
    bad = call(s, "gary", "find_table", {**ARGS, "party": 99})
    assert bad["isError"] and "party" in bad["content"][0]["text"]


@pytest.mark.parametrize("url", ["https://www.opentable.co.uk/r/x", "https://opentable.com/", "https://www.opentable.ie/r/a-b-c"])
def test_read_page_never_reads_opentable(url):
    s = make()
    s.pages = object()
    with pytest.raises(ws.Refused, match="OpenTable"):
        s.read_page("gary", url, "?")
    assert s.seen == []


def test_the_reader_config_carries_tables_off_and_nothing_else_changes():
    agents = {"gary": {"web": {"enabled": True}}, "robin": {"web": {"enabled": True}}}
    tokens = {"gary": "tg", "robin": "tr"}
    plain = wh.reader_config(agents, tokens, [], [])
    assert all("tables" not in a for a in plain["agents"].values())
    cfg = wh.reader_config(agents, tokens, [], [], tables_off=["robin", "nobody"])
    assert cfg["agents"] == {"gary": {"token": "tg"}, "robin": {"token": "tr", "tables": "none"}}
    assert ws.Service("x", cfg["agents"], ws.Filter([])).tables_off == {"robin"}


def test_the_sandbox_rules_let_find_table_through_and_the_household_agent_never_gets_it():
    from pathlib import Path
    import yaml
    from gateway import agent_runtime as art
    root = Path(__file__).resolve().parents[2] / "infra" / "agent-image"
    for name in ("policy.yaml", "boundary.yaml"):
        web = yaml.safe_load((root / name).read_text())["network_policies"]["web"]
        tools = web["endpoints"][0]["rules"][-1]["allow"]["tool"]["any"]
        assert "find_table" in tools and "search_web" in tools
    assert "find_table" not in art.HOUSEHOLD_READER_TOOLS


def test_the_soul_and_the_timeline_words_and_the_site_note_exist():
    from pathlib import Path
    from gateway import network_approvals as na, run_timeline as rt
    soul = (Path(__file__).resolve().parents[2] / "souls" / "_shared" / "tables.md").read_text()
    assert "find_table" in soul and "cannot book a table yourself" in soul
    assert rt.doing_words("mcp__logos_web__find_table") == "looking for a table"
    assert na.SITES["opentable.co.uk"][1] == na.NOT_NEEDED and na.SITES["opentable.com"][1] == na.NOT_NEEDED
