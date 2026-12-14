"""logos-buy-cards: the options a product search found reach the chat as cards, even when the model left the links out."""
import importlib.util
import json
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[2] / "infra" / "agent-plugins" / "logos-buy-cards" / "__init__.py"


def load():
    spec = importlib.util.spec_from_file_location("logos_buy_cards_test", PLUGIN)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


A, B, C = "of_" + "a" * 24, "of_" + "b" * 24, "of_" + "c" * 24


def result(*ids):
    return json.dumps({"note": "n", "options": [{"name": f"Kettle {i}", "price": "£20", "markdown": f"[Kettle {i}](#/buy/{i})"} for i in ids]})


def test_links_added_when_the_answer_has_none():
    m = load()
    m._seen(tool_name="mcp_logos_web_find_product", result=result(A, B), session_id="s1")
    out = m._finish(response_text="Here are two kettles I found.", session_id="s1")
    assert out == f"Here are two kettles I found.\n\n[Kettle {A}](#/buy/{A})\n[Kettle {B}](#/buy/{B})"


def test_an_answer_that_kept_some_links_is_left_alone():
    m = load()
    m._seen(tool_name="find_product", result=result(A, B, C), session_id="s1")
    assert m._finish(response_text=f"The best: [Kettle](#/buy/{B})", session_id="s1") is None


def test_several_searches_in_one_turn_all_count_once():
    m = load()
    m._seen(tool_name="find_product", result=result(A, B), session_id="s1")
    m._seen(tool_name="find_product", result=result(B, C), session_id="s1")
    out = m._finish(response_text="Found some.", session_id="s1")
    assert out.count("#/buy/") == 3 and out.count(f"#/buy/{B}") == 1


def test_other_tools_sessions_and_later_turns_untouched():
    m = load()
    m._seen(tool_name="web_search", result=result(A), session_id="s1")
    assert m._finish(response_text="Nothing.", session_id="s1") is None
    m._seen(tool_name="find_product", result=result(A), session_id="s1")
    assert m._finish(response_text="Other chat.", session_id="s2") is None
    assert m._finish(response_text="First.", session_id="s1") is not None
    assert m._finish(response_text="Next turn, no search.", session_id="s1") is None


def test_a_search_that_found_nothing_adds_nothing():
    m = load()
    m._seen(tool_name="find_product", result=json.dumps({"note": "n", "options": []}), session_id="s1")
    assert m._finish(response_text="I found nothing.", session_id="s1") is None


def test_a_result_given_as_escaped_json_text_and_a_made_up_link_shape():
    m = load()
    m._seen(tool_name="find_product", result={"content": [{"type": "text", "text": result(A)}]}, session_id="s1")
    assert f"#/buy/{A}" in m._finish(response_text="Here.", session_id="s1")
    m._seen(tool_name="find_product", result='{"markdown": "[x](#/buy/of_123)"}', session_id="s1")
    assert m._finish(response_text="Here.", session_id="s1") is None
