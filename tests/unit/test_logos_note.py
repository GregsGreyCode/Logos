"""Every plugin that adds to a turn marks it as Logos's (infra/agent-plugins/logos_note.py, 7 Dec).

hermes appends a pre_llm_call hook's context to the person's own message; text that does not say where it came
from reads as theirs.
"""
import importlib.util
import re
from pathlib import Path

PLUGINS = Path(__file__).resolve().parents[2] / "infra" / "agent-plugins"


def _helper():
    spec = importlib.util.spec_from_file_location("logos_note_test", PLUGINS / "logos_note.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_a_note_says_it_is_from_logos_and_not_the_person():
    assert _helper().from_logos("  Timing: late. ") == "[Note from Logos, not from your person: Timing: late.]"


def test_every_context_a_plugin_adds_goes_through_from_logos():
    found = 0
    for init in sorted(PLUGINS.glob("*/__init__.py")):
        src = init.read_text()
        if "pre_llm_call" not in src:
            continue
        for m in re.finditer(r'["\']context["\']\s*:\s*(\S+)', src):
            if m.group(1).startswith("from_logos("):
                found += 1
                continue
            assert False, f"{init.parent.name}: a context not marked with from_logos: {m.group(0)}"
    assert found >= 6


def test_the_helper_reaches_every_agent():
    from gateway import agent_runtime
    assert (PLUGINS / agent_runtime.NOTE_HELPER).is_file()
    assert agent_runtime.NOTE_HELPER not in agent_runtime.LOGOS_PLUGINS
