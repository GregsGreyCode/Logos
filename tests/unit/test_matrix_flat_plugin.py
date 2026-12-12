"""logos-matrix-flat marks hermes' Matrix adapter as able to post scheduled messages in the chat."""
import importlib.util
import sys
import types
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[2] / "infra" / "agent-plugins" / "logos-matrix-flat" / "__init__.py"


def load():
    spec = importlib.util.spec_from_file_location("logos_matrix_flat_test", PLUGIN)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_marks_a_loaded_matrix_adapter(monkeypatch):
    class MatrixAdapter:
        supports_inchannel_continuable = False
    fake = types.ModuleType("hermes_plugins.platforms__matrix.adapter")
    fake.MatrixAdapter = MatrixAdapter
    monkeypatch.setitem(sys.modules, "hermes_plugins.platforms__matrix.adapter", fake)
    load().register(None)
    assert MatrixAdapter.supports_inchannel_continuable is True


def test_waits_for_the_adapter_when_it_loads_later(monkeypatch):
    mod = load()
    started = []
    monkeypatch.setattr(mod.threading, "Thread", lambda **k: types.SimpleNamespace(start=lambda: started.append(k["name"])))
    for name in [n for n in sys.modules if n.endswith(mod.ADAPTER_MODULE_SUFFIX)]:
        monkeypatch.delitem(sys.modules, name)
    mod.register(None)
    assert started == ["logos-matrix-flat"]


def test_the_home_channel_prompt_is_not_sent_other_notices_are():
    """12 Dec (a clean install): the household agent's first message in a new chat was hermes' "No home channel is
    set for Matrix… Type /sethome". Logos sets where scheduled messages go, so that prompt is dropped."""
    import asyncio
    mod = load()
    sent = []

    class Notices:
        async def _deliver_platform_notice(self, source, content):
            sent.append(content)

    assert mod.quiet_home_prompt(Notices) and mod.quiet_home_prompt(Notices)      # once is enough; again is a no-op
    matrix = types.SimpleNamespace(platform=types.SimpleNamespace(value="matrix"))
    slack = types.SimpleNamespace(platform=types.SimpleNamespace(value="slack"))
    prompt = ("📬 No home channel is set for Matrix. A home channel is where Hermes delivers cron job results and "
              "cross-platform messages.\n\nType /sethome to make this chat your home channel, or ignore to skip.")
    for source, content in ((matrix, prompt), (matrix, "⚠️ Something else"), (slack, prompt)):
        asyncio.run(Notices()._deliver_platform_notice(source, content))
    assert sent == ["⚠️ Something else", prompt]


def test_outside_an_agent_nothing_is_wrapped_and_register_still_works(monkeypatch):
    mod = load()
    monkeypatch.setattr(mod, "_notices_class", lambda: None)
    monkeypatch.setattr(mod.threading, "Thread", lambda **k: types.SimpleNamespace(start=lambda: None))
    mod.register(None)
