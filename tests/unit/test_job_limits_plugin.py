"""logos-job-limits: a scheduled job never sends on the noticeboard (22 Nov)."""
import importlib.util
import json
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
    jl._remember(session_id="bins-friday", platform="cron", user_message="Every Friday: tell Béla's agent the bins go out.")
    jl._remember(session_id="gary-chat", platform="matrix", user_message=MARKED)
    out = jl._check(tool_name="send_message", session_id="digest-run", args={"to": "household"})
    assert out["action"] == "block" and "scheduled job" in out["message"]
    assert jl._check(tool_name="mcp_noticeboard_send_message", session_id="digest-run")["action"] == "block"
    assert jl._check(tool_name="send_message", session_id="gary-chat") is None          # its person asked
    assert jl._check(tool_name="send_message", session_id="bins-friday") is None        # set up by its person
    assert jl._check(tool_name="read_messages", session_id="digest-run") is None         # reading is fine
    assert jl._check(tool_name="send_message", session_id="never-seen") is None
    assert "refused" in (tmp_path / "logs" / "job-limits.log").read_text()


def test_registers_both_hooks_and_forgets_old_sessions(tmp_path, monkeypatch):
    jl = load(tmp_path, monkeypatch)
    hooks, middleware = [], []
    jl.register(types.SimpleNamespace(register_hook=lambda name, fn: hooks.append(name),
                                      register_middleware=lambda kind, fn: middleware.append((kind, fn))))
    assert hooks == ["pre_llm_call", "pre_tool_call", "post_tool_call", "post_api_request", "transform_llm_output",
                     "post_llm_call"]
    assert middleware == [("llm_request", jl.strip_tools)]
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


def _read_result(messages=(), waiting=()):
    """read_messages's result as hermes hands it to post_tool_call: the MCP text wrapped in {"result": ...}."""
    return json.dumps({"result": json.dumps({"messages": list(messages), "waiting_for_your_answer": list(waiting),
                                             "expired_requests": [], "you_can_write_to": []})})


def test_the_household_check_may_answer_its_own_peoples_open_questions_and_nothing_else(tmp_path, monkeypatch):
    """30 Nov: the household agent's check is told to answer a member's question (f2110ca7), but it is a Logos job,
    so every send was refused and the question was never answered. Its prompt carries a second mark naming its
    people's agents. 1 Dec: only an answer to an open question one of them asked, as read_messages showed it in that
    job, goes through, and only back to the asker: not a reminder or a shared change, not a made-up id, not twice."""
    jl = load(tmp_path, monkeypatch)
    from gateway.agent_runtime import LOGOS_ANSWERS_MARK, noticeboard_check_prompt
    jobs = Path(__file__).resolve().parents[2] / "infra" / "agent-jobs"
    house = noticeboard_check_prompt(jobs, {"name": "household", "role": "household"}, ["alex", "sam"])
    personal = noticeboard_check_prompt(jobs, {"name": "alex"}, [])
    assert LOGOS_ANSWERS_MARK.startswith(jl.ANSWERS_MARK) and LOGOS_ANSWERS_MARK + "alex, sam.]" in house
    assert jl.ANSWERS_MARK not in personal
    jl._remember(session_id="house-check", platform="cron", user_message="[cron notice]\n\n" + house)
    jl._remember(session_id="alex-check", platform="cron", user_message="[cron notice]\n\n" + personal)
    assert jl._answers["house-check"] == {"alex", "sam"} and "alex-check" not in jl._answers

    answer = {"to": "alex", "kind": "answer", "reply_to": 7, "decision": "accepted", "text": "Thursday."}
    send = "mcp_noticeboard_send_message"
    # Before read_messages showed it, even a real question id is refused.
    assert jl._check(tool_name=send, session_id="house-check", args=answer)["action"] == "block"
    jl._seen(tool_name="mcp_noticeboard_read_messages", session_id="house-check", result=_read_result(
        messages=[{"id": 7, "from": "alex", "kind": "question", "text": "bins?"},
                  {"id": 8, "from": "sam", "kind": "reminder", "text": "boiler Friday"},
                  {"id": 9, "from": "sam", "kind": "shared_change", "text": "add dinner"},
                  {"id": 10, "from": "guest", "kind": "question", "text": "wifi?"},           # not one of its people
                  {"id": 11, "from": "sam", "kind": "question", "text": "x", "already_answered": True},
                  {"id": 12, "from": "sam", "kind": "question", "text": "y", "expired": True}],
        waiting=[{"id": 5, "from": "sam", "kind": "question", "text": "when is the dentist?"}]))
    assert jl._questions["house-check"] == {7: "alex", 5: "sam"}

    refused = jl._check(tool_name=send, session_id="house-check", args={**answer, "to": "sam"})   # not the asker
    assert refused["action"] == "block" and "only a question" in refused["message"]
    for rid, to in ((8, "sam"), (9, "sam"), (10, "guest"), (11, "sam"), (12, "sam"), (99, "alex"), ("x", "alex")):
        out = jl._check(tool_name=send, session_id="house-check", args={**answer, "reply_to": rid, "to": to})
        assert out["action"] == "block", rid
    assert jl._check(tool_name=send, session_id="house-check", args=answer) is None
    assert jl._check(tool_name=send, session_id="house-check", args=answer)["action"] == "block"      # once only
    assert jl._check(tool_name="send_message", session_id="house-check",
                     args='{"kind": "answer", "reply_to": 5, "to": "sam", "decision": "accepted", "text": "Tue"}') is None
    for other in ({"to": "sam", "kind": "fyi", "text": "x"}, {"to": "sam", "kind": "question", "text": "y"}, None):
        assert jl._check(tool_name="send_message", session_id="house-check", args=other)["action"] == "block"

    # A person's own check: never, even after reading a question.
    jl._seen(tool_name="read_messages", session_id="alex-check",
             result=_read_result(messages=[{"id": 7, "from": "sam", "kind": "question"}]))
    assert "alex-check" not in jl._questions
    assert jl._check(tool_name="send_message", session_id="alex-check", args=answer)["action"] == "block"
    # The mark in a chat (someone pasting it) gives nothing: only a scheduled job is remembered at all.
    jl._remember(session_id="chat", platform="matrix", user_message=house)
    assert "chat" not in jl._answers
    # A household check installed before 1 Dec (the mark without names) may answer nothing until `up` re-creates it.
    old_mark = "[Logos job may answer: kind \"answer\" on the noticeboard, to its own people's questions.]"
    jl._remember(session_id="old-check", platform="cron", user_message=house.replace(LOGOS_ANSWERS_MARK + "alex, sam.]", old_mark))
    jl._seen(tool_name="read_messages", session_id="old-check",
             result=_read_result(messages=[{"id": 7, "from": "alex", "kind": "question"}]))
    assert jl._check(tool_name=send, session_id="old-check", args=answer)["action"] == "block"
    log = (tmp_path / "logs" / "job-limits.log").read_text()
    assert "answer_let_through" in log and "answer_refused" in log


# ── 7 Dec: a task that goes round in circles is stopped, and a job that ends that way says nothing ─────────────

def _peek_script():
    spec = importlib.util.spec_from_file_location("logos_noticeboard_peek_test", PLUGIN.parents[2] / "agent-jobs" / "noticeboard_peek.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_three_refusals_of_the_same_call_stop_the_task(tmp_path, monkeypatch):
    """7 Dec: a noticeboard check asked for the same missing page 34 times, every one after the third refused, until
    hermes's step cap. Three refusals now stop the task: no more tools, and the next request goes without them."""
    jl = load(tmp_path, monkeypatch)
    jl._remember(session_id="check", platform="cron", user_message=MARKED)
    page = {"path": "inbox/2026-01-15.md"}
    got = [jl._check(tool_name="read_file", args=dict(page), session_id="check") for _ in range(6)]
    assert got[:3] == [None, None, None]
    assert "Not run: you have already made this exact call" in got[3]["message"] and "now stopped" not in got[3]["message"]
    assert got[4]["action"] == "block" and "now stopped" not in got[4]["message"]
    assert got[5]["action"] == "block" and "this task is now stopped" in got[5]["message"]            # the third refusal
    assert jl.stopped("check") == "loop"
    # Stopped: every tool is refused now, not just the repeated one.
    assert "now stopped" in jl._check(tool_name="mcp_noticeboard_read_messages", args={}, session_id="check")["message"]
    # The next request to the model goes without tools, and says why: the model answers in words and the turn ends.
    request = {"model": "qwen/qwen3.6-35b-a3b", "messages": [{"role": "user", "content": "check"}],
               "tools": [{"type": "function", "function": {"name": "read_file"}}], "tool_choice": "auto"}
    out = jl.strip_tools(request=request, session_id="check")
    assert "tools" not in out["request"] and "tool_choice" not in out["request"]
    assert out["request"]["messages"][:-1] == request["messages"] and "You have no tools now" in out["request"]["messages"][-1]["content"]
    assert request["tools"]                                                        # the original is not changed
    assert jl.strip_tools(request=request, session_id="another") is None
    # A scheduled job stopped this way ends as a failure with a fixed reason, never with what the model said.
    final = jl._finish(response_text="I've been stuck in a loop trying to read inbox/2026-01-15.md...",
                       session_id="check", platform="cron")
    assert final.split("\n")[0] == "[CRON_FAILURE]" and final.split("\n", 1)[1] == jl.EVIDENCE["loop"]
    log = (tmp_path / "logs" / "job-limits.log").read_text()
    assert "task_stopped" in log and "job_failed" in log and "inbox" not in log
    # A new turn starts afresh.
    jl._remember(session_id="check", platform="cron", user_message=MARKED)
    assert jl.stopped("check") == "" and jl.strip_tools(request=request, session_id="check") is None
    assert jl._check(tool_name="read_file", args={"path": "inbox/2026-12-07.md"}, session_id="check") is None


def test_in_a_chat_a_stopped_task_answers_in_words_and_its_answer_is_kept(tmp_path, monkeypatch):
    jl = load(tmp_path, monkeypatch)
    jl._remember(session_id="alex-chat", platform="matrix", user_message="What is on the shopping list?")
    for _ in range(6):
        jl._check(tool_name="read_file", args={"path": "lists/shopping.md"}, session_id="alex-chat")
    assert jl.stopped("alex-chat") == "loop"
    assert jl.strip_tools(request={"messages": [], "tools": [1]}, session_id="alex-chat")["request"].get("tools") is None
    assert jl._finish(response_text="The list has milk and eggs.", session_id="alex-chat", platform="matrix") is None


def test_a_job_that_ran_out_of_steps_or_was_halted_by_hermes_fails_quietly(tmp_path, monkeypatch):
    """The step cap: hermes asks the model for a summary and hands that over as the job's answer; it went to the chat
    as "[Cron delivery: noticeboard-check]". The model call at agent.max_turns that still asked for tools marks it."""
    jl = load(tmp_path, monkeypatch)
    (tmp_path / "config.yaml").write_text("model:\n  default: qwen/qwen3.6-35b-a3b\nagent:\n  max_turns: 40\n")
    assert jl.max_turns() == 40
    jl._counted(session_id="digest", platform="cron", api_call_count=39, assistant_tool_call_count=1)
    jl._counted(session_id="digest", platform="cron", api_call_count=40, assistant_tool_call_count=0)   # answered in time
    assert jl._finish(response_text="Your week: ...", session_id="digest", platform="cron") is None
    jl._counted(session_id="check", platform="cron", api_call_count=40, assistant_tool_call_count=2)
    assert jl.stopped("check") == "cap"
    assert jl._finish(response_text="Summary of what I found", session_id="check", platform="cron") == (
        "[CRON_FAILURE]\n" + jl.EVIDENCE["cap"])
    jl._counted(session_id="chat", platform="matrix", api_call_count=40, assistant_tool_call_count=2)
    assert jl.stopped("chat") == ""                                                # a chat keeps hermes's own way
    # hermes's own loop guard's answer ("Tell me how you'd like to proceed") is no answer for a job either.
    halt = "I stopped retrying because I kept running read_file 5 times without making progress. Tell me how..."
    assert jl._finish(response_text=halt, session_id="other-job", platform="cron") == "[CRON_FAILURE]\n" + jl.EVIDENCE["loop"]
    assert jl._finish(response_text=halt, session_id="a-chat", platform="matrix") is None
    for normal in ("[SILENT]", "Sam's agent is asking: is Alex free on Saturday?", "[CRON_FAILURE]\nthe model said so"):
        assert jl._finish(response_text=normal, session_id="fresh-job", platform="cron") is None
    # The words gateway/run_timeline.py finds in the run's error, to show why it failed.
    from gateway import run_timeline
    assert [why for why, words in run_timeline.STOPPED if words in jl.EVIDENCE[why]] == ["loop", "cap"]


def test_every_logos_job_that_speaks_sends_its_failures_nowhere():
    """A failed run's notice goes to the job's failure lane; for Logos's own jobs that is local, so a job stopped for
    going round in circles leaves nothing in the chat (it shows on the Activity page and in the failure digest)."""
    import re
    src = (PLUGIN.parents[3] / "gateway" / "agent_runtime.py").read_text()
    creates = re.findall(r"cron create --name (\S+) (.*?)(?:\"\$\(cat\)\"|\"\)|'\))", src, re.S)
    model_jobs = [(n, rest) for n, rest in creates if "--no-agent" not in rest]
    assert len(model_jobs) >= 6, model_jobs
    for name, rest in model_jobs:
        assert "--deliver local" in rest or "--failure-deliver local" in rest, name


def test_the_noticeboard_check_is_given_its_messages_and_marks_them_read_only_once_it_answered(tmp_path, monkeypatch):
    """7 Dec: the check's model never called read_messages. Logos now puts what is new into its prompt; it stays unread
    until the check has answered, so a check that fails or is stopped leaves it for the next one."""
    jl = load(tmp_path, monkeypatch)
    peek = _peek_script()
    assert peek.MARK == jl.FETCHED_MARK
    assert peek.text({"messages": [], "waiting_for_your_answer": [{"id": 3}], "expired_requests": []}) == ""   # nothing new
    assert peek.text(None) == peek.NOT_FETCHED and "call read_messages once" in peek.NOT_FETCHED
    board = {"messages": [{"id": 7, "from": "sam", "kind": "question", "text": "Free on Saturday?"},
                          {"id": 8, "from": "sam", "kind": "fyi", "text": "Boiler Friday."}],
             "waiting_for_your_answer": [], "expired_requests": [{"id": 4, "to": "sam", "kind": "reminder", "text": "x"}],
             "you_can_write_to": [{"name": "sam"}]}
    out = peek.text(board)
    assert out.startswith(peek.MARK + "\n") and json.loads(out.split("\n")[1])["messages"] == board["messages"]
    assert "you_can_write_to" not in out
    assert not out.strip().splitlines()[-1].startswith("{")              # hermes's wake gate reads only the last line
    from gateway.agent_runtime import noticeboard_check_prompt
    jobs = PLUGIN.parents[2] / "agent-jobs"
    instructions = noticeboard_check_prompt(jobs, {"name": "alex"}, [])
    assert "Do not call read_messages" in instructions and "call read_messages once" in instructions
    # As hermes builds the job's prompt: the script's output first, then the instructions.
    prompt = ("[IMPORTANT: You are running as a scheduled cron job.]\n\n## Script Output\nThe following data was "
              f"collected by a pre-run script.\n\n```\n{out}\n```\n\n{instructions}")
    marked = []
    monkeypatch.setattr(jl, "post_seen", lambda ids, expired: marked.append((ids, expired)) or True)

    # A check that was stopped: nothing is marked read.
    jl._remember(session_id="check-1", platform="cron", user_message=prompt)
    assert jl._fetched["check-1"] == {"ids": [7, 8], "expired": [4]}
    for _ in range(6):
        jl._check(tool_name="read_file", args={"path": "inbox/x.md"}, session_id="check-1")
    final = jl._finish(response_text="I was stuck...", session_id="check-1", platform="cron")
    jl._after(session_id="check-1", platform="cron", assistant_response=final)
    assert marked == []
    # A check whose answer hermes records as failed (the model's own [CRON_FAILURE]), or that said nothing: the same.
    jl._remember(session_id="check-2", platform="cron", user_message=prompt)
    jl._after(session_id="check-2", platform="cron", assistant_response="[CRON_FAILURE]\nno")
    jl._remember(session_id="check-3", platform="cron", user_message=prompt)
    jl._after(session_id="check-3", platform="cron", assistant_response="")
    assert marked == [] and "left_unread" in (tmp_path / "logs" / "job-limits.log").read_text()
    # The next check answered: exactly what its prompt carried is marked read.
    jl._remember(session_id="check-4", platform="cron", user_message=prompt)
    jl._after(session_id="check-4", platform="cron", assistant_response="Sam's agent is asking: are you free on Saturday?")
    assert marked == [([7, 8], [4])]
    jl._after(session_id="check-4", platform="cron", assistant_response="again")             # once only
    assert len(marked) == 1
    # [SILENT] is an answer too (only FYIs nobody needs to hear about).
    jl._remember(session_id="check-5", platform="cron", user_message=prompt)
    jl._after(session_id="check-5", platform="cron", assistant_response="[SILENT]")
    assert len(marked) == 2
    # A chat that quotes the block marks nothing.
    jl._remember(session_id="chat", platform="matrix", user_message=prompt)
    jl._after(session_id="chat", platform="matrix", assistant_response="ok")
    assert len(marked) == 2


def test_the_household_may_answer_a_question_it_was_given_without_read_messages(tmp_path, monkeypatch):
    jl = load(tmp_path, monkeypatch)
    from gateway.agent_runtime import noticeboard_check_prompt
    jobs = PLUGIN.parents[2] / "agent-jobs"
    house = noticeboard_check_prompt(jobs, {"name": "household", "role": "household"}, ["alex", "sam"])
    out = _peek_script().text({"messages": [{"id": 7, "from": "alex", "kind": "question", "text": "bins?"},
                                            {"id": 8, "from": "sam", "kind": "reminder", "text": "x"}],
                               "waiting_for_your_answer": [{"id": 5, "from": "sam", "kind": "question", "text": "y"}],
                               "expired_requests": []})
    jl._remember(session_id="house-check", platform="cron", user_message=f"```\n{out}\n```\n\n{house}")
    assert jl._questions["house-check"] == {7: "alex", 5: "sam"}
    answer = {"to": "alex", "kind": "answer", "reply_to": 7, "decision": "accepted", "text": "Tuesday."}
    assert jl._check(tool_name="mcp_noticeboard_send_message", session_id="house-check", args=answer) is None
    assert jl._check(tool_name="mcp_noticeboard_send_message", session_id="house-check",
                     args={**answer, "reply_to": 8, "to": "sam"})["action"] == "block"


def test_a_failed_mark_leaves_them_for_the_next_check(tmp_path, monkeypatch):
    jl = load(tmp_path, monkeypatch)
    monkeypatch.delenv("LOGOS_NOTICEBOARD_POLL_URL", raising=False)
    monkeypatch.delenv("LOGOS_NOTICEBOARD_TOKEN", raising=False)
    assert jl.post_seen([1], []) is False                                  # no address: nothing to do
    (tmp_path / ".env").write_text("LOGOS_NOTICEBOARD_POLL_URL=http://127.0.0.1:9\nLOGOS_NOTICEBOARD_TOKEN=t\n")
    jl._fetched["c"] = {"ids": [1], "expired": []}
    jl._after(session_id="c", platform="cron", assistant_response="Done.")    # refused connection: logged, not raised
    assert "mark_read_failed" in (tmp_path / "logs" / "job-limits.log").read_text()


def test_a_mail_check_with_nothing_to_add_says_nothing(tmp_path, monkeypatch):
    """9 Dec: "Nothing with a date, just a job alert digest. Marking as processed." reached the chat. The job writes
    only when propose_event added, changed or drafted something; anything else it says becomes [SILENT]."""
    jl = load(tmp_path, monkeypatch)
    mail = jl.MARK + " its reply goes to your person only; it sends nothing to anyone else.]\n\n" + jl.MAIL_JOB + " New emails..."
    jl._remember(session_id="mail-1", platform="cron", user_message=mail)
    assert jl._finish(response_text="Nothing with a date. Marking as processed.", session_id="mail-1", platform="cron") == "[SILENT]"
    assert jl._finish(response_text="[SILENT]", session_id="mail-1", platform="cron") is None
    # Already in the calendar: still nothing to say.
    jl._seen(tool_name="mcp_calendar_propose_event", session_id="mail-1",
             result={"result": json.dumps({"already": {}, "note": "This is already in the calendar; nothing new was made."})})
    assert jl._finish(response_text="It was there already.", session_id="mail-1", platform="cron") == "[SILENT]"
    # Something added, or a draft to confirm: the job's line goes through as written.
    for n, note in enumerate(("ADDED to the calendar. Tell your person in one line.", "NOT added: saved as a draft for your person to confirm.")):
        sid = f"mail-add-{n}"
        jl._remember(session_id=sid, platform="cron", user_message=mail)
        jl._seen(tool_name="mcp_calendar_propose_event", session_id=sid, result={"result": json.dumps({"note": note})})
        assert jl._finish(response_text="Added from Sam's email: Dentist, Friday.", session_id=sid, platform="cron") is None
    # Another job, and a chat, are left alone.
    jl._remember(session_id="digest-9", platform="cron", user_message=jl.MARK + " ...]\n\nWeekly digest.")
    assert jl._finish(response_text="Your week: ...", session_id="digest-9", platform="cron") is None
    assert jl._finish(response_text="Nothing with a date.", session_id="a-chat", platform="matrix") is None
