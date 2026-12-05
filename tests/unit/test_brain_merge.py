"""Brain phase 2 (5 Dec): a person's edit and a change made underneath it (the agent, another device) are merged
line by line; changes to different lines are both kept, changes to the same lines are a clash to pick from."""
import time

from gateway.brain_merge import merge3, norm, resolve

BASE = "# Quotes\n\n## Summary\n- one\n- two\n- three\n\n## Decisions\n- oak\n"


def test_nothing_changed_or_both_the_same():
    assert merge3(BASE, BASE, BASE) == {"clean": True, "text": BASE, "parts": [{"text": BASE}]}
    same = BASE + "- four\n"
    assert merge3(BASE, same, same)["text"] == same
    # one side only
    assert merge3(BASE, BASE, same) == {"clean": True, "text": same, "parts": [{"text": same}]}
    assert merge3(BASE, same, BASE)["text"] == same


def test_changes_to_different_lines_are_both_kept():
    theirs = BASE.replace("- one", "- ONE")
    mine = BASE.replace("- oak", "- oak, not quartz")
    m = merge3(BASE, theirs, mine)
    assert m["clean"] and m["text"] == BASE.replace("- one", "- ONE").replace("- oak", "- oak, not quartz")
    # neighbouring lines are different lines
    m = merge3(BASE, BASE.replace("- one", "- 1"), BASE.replace("- two", "- 2"))
    assert m["clean"] and "- 1\n- 2\n" in m["text"]
    # an addition before a line the other side changed, and one after it
    m = merge3(BASE, BASE.replace("- two\n", "- new\n- two\n"), BASE.replace("- two", "- TWO"))
    assert m["clean"] and "- one\n- new\n- TWO\n- three\n" in m["text"]


def test_the_same_line_changed_two_ways_is_a_clash():
    theirs = BASE.replace("- two", "- two (agent)")
    mine = BASE.replace("- two", "- two (me)")
    m = merge3(BASE, theirs, mine)
    assert not m["clean"]
    clash = [p for p in m["parts"] if "mine" in p]
    assert clash == [{"mine": "- two (me)\n", "theirs": "- two (agent)\n", "heading": "Summary", "line": 5, "nth": 2}]
    assert m["text"] == mine                                   # nothing typed is lost meanwhile
    assert resolve(m["parts"], "mine") == mine and resolve(m["parts"], "theirs") == theirs
    assert resolve(m["parts"], "both") == BASE.replace("- two\n", "- two (me)\n- two (agent)\n")


def test_two_additions_at_the_same_place_clash_and_keep_both_keeps_both():
    m = merge3(BASE, BASE + "- the agent's line\n", BASE + "- my line\n")
    assert not m["clean"] and m["parts"][-1]["mine"] == "- my line\n" and m["parts"][-1]["heading"] == "Decisions"
    assert resolve(m["parts"], "both").endswith("- oak\n- my line\n- the agent's line\n")


def test_deleted_on_one_side_edited_on_the_other():
    m = merge3(BASE, BASE.replace("- three\n", ""), BASE.replace("- three", "- three!"))
    assert not m["clean"] and [p for p in m["parts"] if "mine" in p][0] == {
        "mine": "- three!\n", "theirs": "", "heading": "Summary", "line": 6, "nth": 3}
    # deleted on one side, untouched on the other: deleted
    m = merge3(BASE, BASE.replace("- three\n", ""), BASE.replace("- oak", "- oak!"))
    assert m["clean"] and "- three" not in m["text"] and "- oak!" in m["text"]


def test_line_ends_and_the_last_newline_do_not_count_as_changes():
    assert norm("a\r\nb") == "a\nb\n" and norm("") == ""
    theirs = BASE.replace("\n", "\r\n").replace("- one", "- ONE")
    m = merge3(BASE.rstrip("\n"), theirs, BASE.replace("- oak", "- elm"))
    assert m["clean"] and "- ONE\n" in m["text"] and "- elm\n" in m["text"] and "\r" not in m["text"]


def test_a_big_page_merges_quickly():
    base = "".join(f"- line {i}\n" for i in range(12000))           # ~ 150 KB
    theirs = base.replace("- line 10\n", "- line ten\n")
    mine = base.replace("- line 11990\n", "- line eleven thousand nine hundred and ninety\n")
    t = time.monotonic()
    m = merge3(base, theirs, mine)
    assert m["clean"] and "- line ten\n" in m["text"] and "eleven thousand" in m["text"]
    assert time.monotonic() - t < 3
