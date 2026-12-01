"""logos-job-limits: a scheduled job never sends on the noticeboard (Greg, 22 Nov)."""
import importlib.util
import types
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[2] / "infra" / "agent-plugins" / "logos-job-limits" / "__init__.py"


def load(tmp_path, monkeypatch):
    (tmp_path / "logs").mkdir(exist_ok=True)
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    spec = importlib.util.spec_from_file_location("logos_job_limits_test", PLUGIN)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


MARKED = "[IMPORTANT: You are running as a scheduled cron job.]\n\n[Logos job: its reply goes to your person only; it sends nothing to anyone else.]\n\nWeekly digest…"


def test_logos_own_jobs_cannot_send_but_a_chat_or_a_persons_own_job_can(tmp_path, monkeypatch):
    jl = load(tmp_path, monkeypatch)
    from gateway.agent_runtime import LOGOS_JOB_MARK
    assert LOGOS_JOB_MARK.startswith(jl.MARK)                  # the plugin knows the mark the runtime writes
    jl._remember(session_id="digest-run", platform="cron", user_message=MARKED)
    jl._remember(session_id="bins-friday", platform="cron", user_message="Every Friday: tell Béré's agent the bins go out.")
    jl._remember(session_id="greg-chat", platform="matrix", user_message=MARKED)
    out = jl._check(tool_name="send_message", session_id="digest-run", args={"to": "household"})
    assert out["action"] == "block" and "scheduled job" in out["message"]
    assert jl._check(tool_name="mcp_noticeboard_send_message", session_id="digest-run")["action"] == "block"
    assert jl._check(tool_name="send_message", session_id="greg-chat") is None          # its person asked
    assert jl._check(tool_name="send_message", session_id="bins-friday") is None        # set up by its person
    assert jl._check(tool_name="read_messages", session_id="digest-run") is None         # reading is fine
    assert jl._check(tool_name="send_message", session_id="never-seen") is None
    assert "refused" in (tmp_path / "logs" / "job-limits.log").read_text()


def test_registers_both_hooks_and_forgets_old_sessions(tmp_path, monkeypatch):
    jl = load(tmp_path, monkeypatch)
    hooks = []
    jl.register(types.SimpleNamespace(register_hook=lambda name, fn: hooks.append(name)))
    assert hooks == ["pre_llm_call", "pre_tool_call"]
    for i in range(jl.KEEP + 20):
        jl._remember(session_id=f"s{i}", platform="cron", user_message=MARKED)
    assert len(jl._jobs) == jl.KEEP and "s0" not in jl._jobs
    assert not jl.blocked("resend_messages") and jl.blocked("noticeboard.send_message")


def test_the_same_call_over_and_over_is_refused_after_three(tmp_path, monkeypatch):
    """28 Nov: a noticeboard check read the same empty note 150 times in 13 minutes."""
    jl = load(tmp_path, monkeypatch)
    note = {"path": "/opt/data/brain/inbox/2026-11-23.md"}
    got = [jl._check(tool_name="read_file", args=dict(note), session_id="check-run") for _ in range(5)]
    assert got[:3] == [None, None, None]
    assert got[3]["action"] == "block" and "3 times" in got[3]["message"] and got[4]["action"] == "block"
    assert jl._check(tool_name="read_file", args={"path": "/opt/data/brain/inbox/2026-11-28.md"}, session_id="check-run") is None
    assert jl._check(tool_name="read_file", args=dict(note), session_id="another-chat") is None
    assert jl.repeated("check-run", "read_file", note, now=10 ** 10) == 1          # a new task later starts again
    assert "repeat_refused" in (tmp_path / "logs" / "job-limits.log").read_text()


def test_the_household_check_may_answer_its_own_peoples_questions_and_nothing_else(tmp_path, monkeypatch):
    """30 Nov: the household agent's check is told to answer a member's question (f2110ca7), but it is a Logos job,
    so every send was refused and the question was never answered. Its prompt carries a second mark: kind "answer"
    goes through, anything else is still refused, and no other job gets it."""
    jl = load(tmp_path, monkeypatch)
    from gateway.agent_runtime import LOGOS_ANSWERS_MARK, noticeboard_check_prompt
    jobs = Path(__file__).resolve().parents[2] / "infra" / "agent-jobs"
    house = noticeboard_check_prompt(jobs, {"name": "household", "role": "household"}, ["alex", "sam"])
    personal = noticeboard_check_prompt(jobs, {"name": "alex"}, [])
    assert LOGOS_ANSWERS_MARK.startswith(jl.ANSWERS_MARK) and LOGOS_ANSWERS_MARK in house
    assert jl.ANSWERS_MARK not in personal
    jl._remember(session_id="house-check", platform="cron", user_message="[cron notice]\n\n" + house)
    jl._remember(session_id="alex-check", platform="cron", user_message="[cron notice]\n\n" + personal)
    answer = {"to": "alex", "kind": "answer", "reply_to": 7, "decision": "accepted", "text": "Thursday."}
    assert jl._check(tool_name="mcp_noticeboard_send_message", session_id="house-check", args=answer) is None
    assert jl._check(tool_name="send_message", session_id="house-check", args='{"kind": "answer"}') is None
    for other in ({"to": "sam", "kind": "fyi", "text": "x"}, {"to": "sam", "kind": "question", "text": "y"}, None):
        assert jl._check(tool_name="send_message", session_id="house-check", args=other)["action"] == "block"
    assert jl._check(tool_name="send_message", session_id="alex-check", args=answer)["action"] == "block"
    # the mark in a chat (someone pasting it) gives nothing: only a scheduled job is remembered at all
    jl._remember(session_id="chat", platform="matrix", user_message=house)
    assert "chat" not in jl._answers
    assert "answer_let_through" in (tmp_path / "logs" / "job-limits.log").read_text()
