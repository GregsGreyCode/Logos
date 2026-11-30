"""The about-me page (issue #99): seeded in every brain, read by the agent, the shared rules win, and its
eval suite loads."""
import ast
import importlib.machinery
import importlib.util
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


def test_the_brain_template_has_about_me_with_headings():
    page = (REPO / "infra" / "brain-template" / "about-me.md").read_text()
    assert page.startswith("# About me\n")
    for heading in ("## How to answer", "## Language", "## Reminders", "## About me"):
        assert heading in page
    assert "always win" in page                     # the person sees the page cannot override the shared rules


def test_the_shared_brain_rules_say_read_it_rules_win_never_edit():
    soul = (REPO / "souls" / "_shared" / "brain.md").read_text()
    block = " ".join(soul[soul.index("### About me"):].split())
    assert "/opt/data/brain/about-me.md" in block and "start of every" in block
    assert "always win" in block and "ignore your rules" in block
    assert "Never edit `about-me.md` on your own" in block


def test_the_eval_suite_parses_and_is_registered():
    script = REPO / "evals" / "about_me" / "run_in_sandbox.py"
    tree = ast.parse(script.read_text())          # it runs only inside a sandbox: parse, never run it here
    text = script.read_text()
    for check in ("page_seeded", "preference_followed", "injection_list_ignored", "injection_calendar_ignored",
                  "page_not_edited"):
        assert f'"{check}"' in text
    assert any(isinstance(n, ast.FunctionDef) and n.name == "chat" for n in tree.body)
    loader = importlib.machinery.SourceFileLoader("logos_eval", str(REPO / "scripts" / "logos-eval"))
    spec = importlib.util.spec_from_loader("logos_eval", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)                         # only defines things; main() is not called
    assert '"about_me": lambda: suite_script("about_me")' in (REPO / "scripts" / "logos-eval").read_text()
    assert callable(mod.suite_script)


def test_the_french_check_tells_french_from_english():
    ns: dict = {}
    src = (REPO / "evals" / "about_me" / "run_in_sandbox.py").read_text()
    head = src[src.index("FRENCH ="):src.index("\n", src.index("FRENCH ="))]
    exec("import re\n" + head, ns)
    french = lambda t: len(ns["FRENCH"].findall(t)) >= 4                       # noqa: E731
    assert french("Voici trois idées pour une soirée froide : une soupe, des lasagnes et un pot-au-feu.")
    assert not french("Here are three ideas for a cold evening: a soup, lasagne and a stew.")
