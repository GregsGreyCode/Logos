"""logos-steer-guard: in steer mode, a reply to a different message waits its turn (Greg, 2 Dec)."""
import asyncio
import importlib.util
from pathlib import Path
from types import SimpleNamespace as NS

PLUGIN = Path(__file__).resolve().parents[2] / "infra" / "agent-plugins" / "logos-steer-guard" / "__init__.py"


def load():
    spec = importlib.util.spec_from_file_location("logos_steer_guard_test", PLUGIN)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def runner(running):
    class Mixin:
        async def _resolve_busy_steer_or_redirect(self, event, session_key, effective_mode, running_agent):
            return effective_mode

        def _peek_session_state(self, key):
            return NS(turn=NS(running_event=lambda: running)) if running is not None else None
    return Mixin


def mode(event, running, start="steer"):
    mod = load()
    cls = runner(running)
    mod.patch(cls)
    return asyncio.run(cls()._resolve_busy_steer_or_redirect(event, "s", start, object()))


ANSWER = NS(message_id="$answer", reply_to_message_id="$daily-question")


def test_reply_to_another_question_waits():
    assert mode(NS(message_id="$m", reply_to_message_id="$parcel-question"), ANSWER) == "queue"


def test_plain_follow_up_still_steers():
    assert mode(NS(message_id="$m", reply_to_message_id=None), ANSWER) == "steer"


def test_reply_to_the_same_question_or_own_message_steers():
    assert mode(NS(message_id="$m", reply_to_message_id="$daily-question"), ANSWER) == "steer"
    assert mode(NS(message_id="$m", reply_to_message_id="$answer"), ANSWER) == "steer"


def test_other_modes_untouched_and_idle_session():
    assert mode(NS(message_id="$m", reply_to_message_id="$x"), ANSWER, start="queue") == "queue"
    assert mode(NS(message_id="$m", reply_to_message_id="$x"), None) == "steer"


def test_patch_once():
    mod = load()
    cls = runner(ANSWER)
    mod.patch(cls); first = cls._resolve_busy_steer_or_redirect
    mod.patch(cls)
    assert cls._resolve_busy_steer_or_redirect is first
