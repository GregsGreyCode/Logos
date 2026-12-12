"""Message text in a monospace look (Console amber): the pref read_font, "look" or "sans"."""
from gateway import dashboard_api as d


def test_read_font_takes_only_the_two_choices():
    assert d._pref_ok("read_font", "look") and d._pref_ok("read_font", "sans")
    for bad in ("mono", "", None, 1, ["sans"]):
        assert not d._pref_ok("read_font", bad), bad
