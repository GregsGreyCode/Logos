"""Model profiles (15 Dec, gateway/model_profiles.py, infra/model-profiles/): the guard's model-specific behaviour read
from the profiles, the owner's switches, the testing ground's register, the page's API, and healing tool calls the
model wrote as text (model_guard.parse_tool_text, Healer, heal_whole)."""
import asyncio
import http.client
import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from gateway import model_guard as mg
from gateway import model_profiles as mp

PATH = "/v1/chat/completions"
QWEN36 = "qwen/qwen3.6-35b-a3b"
QWEN4 = "qwen/qwen4-35b-a3b"


@pytest.fixture(autouse=True)
def _repo_profiles():
    """Every test starts from the repo's profiles, no switches; whatever a test sets is undone."""
    mg.use_profiles(mp.compiled(switches={}))
    yield
    mg.use_profiles(mp.compiled(switches={}))


def switched(profile, fix, on=False):
    return mg.use_profiles(mp.compiled(switches={"switches": {profile: {fix: on}}}))


def go(req, acted=None):
    return json.loads(mg.add_presence_penalty(PATH, json.dumps(req).encode(), acted))


# ── the profiles ─────────────────────────────────────────────────────────────────────────────

def test_the_profiles_read_and_every_fix_says_what_why_and_since():
    profiles = mp.load()
    assert {p["id"] for p in profiles} == {"default", "qwen3.6", "qwen4"}
    for p in profiles:
        for f in p["fixes"]:
            assert f["kind"] in mp.KINDS and f["what"] and f["why"] and f["since"], (p["id"], f["id"])
            assert f["kind"] in ("rule", "pc") or f["does"], (p["id"], f["id"])
    reg = {e["id"]: e for e in mp.registry(profiles)}
    # the eight of the old register (infra/model-workarounds.yaml), and healing
    assert set(reg) == {"guard-reasoning-levels", "rule-refused-tool", "pc-tool-call-parser", "guard-presence-penalty",
                        "guard-sampling-qwen4", "guard-sampling-qwen4-pp", "guard-loop-watch", "image-tokens",
                        "guard-heal-tool-calls"}
    assert reg["guard-presence-penalty"]["models"] == ["qwen/qwen3.6*"]
    assert reg["guard-sampling-qwen4-pp"]["models"] == ["qwen/qwen4-35b-a3b-pp"]
    assert reg["guard-reasoning-levels"]["since"] == "6 Dec, Qwen4's template answers 400 to \"medium\""
    assert not (mp.REPO / "infra" / "model-workarounds.yaml").exists()


def test_the_most_particular_pattern_wins_and_an_id_with_its_provider_matches():
    profiles = mp.load()
    pick = lambda m: mp.profile_for(m, profiles)["id"]
    assert pick(QWEN36) == "qwen3.6" and pick("lm-studio/" + QWEN36) == "qwen3.6"
    assert pick(QWEN4) == "qwen4" and pick("qwen/qwen4-35b-a3b-pp") == "qwen4" and pick("lm-studio/qwen/qwen4-35b-a3b-iq3") == "qwen4"
    assert pick("some/other-model") == "default" and pick("") == "default"
    assert mp.order(profiles)[-1] == ["*", "default"]
    assert mg.PROFILES.profile("lm-studio/" + QWEN4)[0] == "qwen4"


def test_a_broken_profile_is_an_error_not_skipped(tmp_path):
    (tmp_path / "a.yaml").write_text("name: A\nmodels: [x/*]\nfixes:\n  - use: b/nope\n")
    with pytest.raises(ValueError, match="b/nope"):
        mp.load(tmp_path)
    (tmp_path / "a.yaml").write_text("name: A\nfixes: []\n")
    with pytest.raises(ValueError, match="models"):
        mp.load(tmp_path)


# ── the guard behaves as before, from the profiles ─────────────────────────────────────────

def test_qwen36_gets_the_presence_penalty_and_only_that_and_its_switch_takes_it_away():
    acted = []
    out = go({"model": QWEN36, "messages": []}, acted)
    assert out["presence_penalty"] == mg.PRESENCE_PENALTY == 1.5 and "temperature" not in out and "top_k" not in out
    assert acted == ["guard-presence-penalty"]
    assert go({"model": QWEN36, "messages": [], "reasoning_effort": "none"})["presence_penalty"] == 1.5
    assert go({"model": QWEN36, "messages": [], "presence_penalty": 0.3})["presence_penalty"] == 0.3
    switched("qwen3.6", "guard-presence-penalty")
    assert "presence_penalty" not in go({"model": QWEN36, "messages": []})
    assert go({"model": "some/other-model", "messages": []})["presence_penalty"] == 1.5    # the default profile's own


def test_qwen4_sampling_and_the_pp_copy_and_their_switches():
    out = go({"model": QWEN4, "messages": []})
    assert (out["temperature"], out["top_p"], out["top_k"], out["presence_penalty"]) == (1.0, 0.95, 20, 0.0)
    quick = go({"model": QWEN4, "messages": [], "reasoning_effort": "none"})
    assert (quick["temperature"], quick["top_p"], quick["top_k"], quick["presence_penalty"]) == (0.7, 0.8, 20, 1.5)
    pp = go({"model": "lm-studio/qwen/qwen4-35b-a3b-pp", "messages": []})
    assert (pp["temperature"], pp["top_p"], pp["top_k"], pp["presence_penalty"]) == (1.0, 0.95, 20, 1.5)
    switched("qwen4", "guard-sampling-qwen4")
    assert "temperature" not in go({"model": QWEN4, "messages": []}) and "presence_penalty" not in go({"model": QWEN4, "messages": []})
    assert go({"model": "qwen/qwen4-35b-a3b-pp", "messages": []}) == {"model": "qwen/qwen4-35b-a3b-pp", "messages": [], "presence_penalty": 1.5}
    switched("qwen4", "guard-sampling-qwen4-pp")
    assert go({"model": "qwen/qwen4-35b-a3b-pp", "messages": []})["presence_penalty"] == 0.0


def test_the_loop_watch_comes_from_the_profile():
    w = mg.loop_watch_for(QWEN36)
    assert (w.ratio, w.window, w.every, w.tool_ratio, w.fix_id) == (8.0, 12000, 2000, 50.0, "guard-loop-watch")
    assert mg.loop_watch_for(QWEN4) is not None and mg.loop_watch_for("x/y") is not None     # every model, as before
    assert mg.loop_watch_for(QWEN36, ratio=0) is None                                       # GUARD_LOOP_RATIO=0: off
    assert mg.warmer_by(QWEN36) == mg.LOOP_TEMPERATURE == 0.3
    switched("qwen3.6", "guard-loop-watch")
    assert mg.loop_watch_for(QWEN36) is None and mg.loop_watch_for(QWEN4) is not None
    # a looping thought is still cut with the profile's figures
    w = mg.loop_watch_for(QWEN4)
    loop = "I should check the list again. " * 900
    events = b"".join(b"data: " + json.dumps({"choices": [{"delta": {"reasoning_content": loop[i:i + 500]}}]}).encode() + b"\n\n"
                      for i in range(0, len(loop), 500))
    assert w.feed(events) and w.why == "thinking"


def test_a_picture_costs_the_profiles_figure_and_nothing_special_with_the_fix_off():
    picture = "data:image/jpeg;base64," + "A" * 100_000
    body = json.dumps({"model": QWEN36, "messages": [{"role": "user", "content": [
        {"type": "image_url", "image_url": {"url": picture}}]}]}).encode()
    acted = []
    est = mg.estimate(body, acted)
    assert est < 10_000 and acted == ["image-tokens"] and mg.image_tokens(QWEN36) == 1600
    assert mg.image_tokens(QWEN4) == 1600 and mg.image_tokens("x/y") == 1600
    switched("qwen3.6", "image-tokens")
    assert mg.image_tokens(QWEN36) == 0 and mg.estimate(body) > 28_000       # the base64 text counts, as before 27 Nov


def test_reasoning_levels_from_the_profile_and_the_pc_level_wins():
    req = lambda effort, model=QWEN4: json.dumps({"model": model, "reasoning_effort": effort}).encode()
    got = lambda body, opts=("low", "high", "xhigh"), pc="default", acted=None: json.loads(
        mg.fix_reasoning(PATH, body, lambda m: list(opts), lambda m: pc, acted)).get("reasoning_effort")
    acted = []
    assert got(req("medium"), acted=acted) == "high" and acted == ["guard-reasoning-levels"]
    assert got(req("minimal")) == "low" and got(req("max")) == "xhigh" and got(req("none")) == "none"
    # the server has not published its levels yet (a copy just swapped in): the profile's thinking_levels
    assert got(req("medium"), opts=()) == "high"
    assert got(req("medium", QWEN36), opts=()) == "medium"                     # Qwen3.6's profile names none
    assert "reasoning_effort" not in json.loads(mg.fix_reasoning(PATH, req("medium", QWEN36), lambda m: ["off", "on"]))
    # 14 Dec (62957442, efd1c5d5): the model PC's thinking level wins over the agent's ask
    assert got(req("medium"), pc="low") == "low" and got(req("high"), pc="off") == "none"
    assert "reasoning_effort" not in json.loads(mg.fix_reasoning(PATH, req("medium"), lambda m: ["high"], lambda m: "low"))
    switched("qwen4", "guard-reasoning-levels")
    assert got(req("medium")) == "medium"                                       # the fix off: as asked
    assert got(req("medium"), pc="low") == "low"                                # the PC's level still wins


def test_the_guard_reads_its_file_again_when_it_changes(tmp_path):
    clock = [0.0]
    path = tmp_path / "profiles.json"
    mp.write_guard_file(tmp_path, mp.compiled(switches={}))
    assert oct(path.stat().st_mode & 0o777) == "0o644"
    seen = []
    prof = mg.Profiles(str(path), clock=lambda: clock[0], log=lambda line, flush=True: seen.append(json.loads(line)))
    assert prof.fix(QWEN36, "presence_penalty")["id"] == "guard-presence-penalty"
    mp.write_guard_file(tmp_path, mp.compiled(switches={"switches": {"qwen3.6": {"guard-presence-penalty": False}}}))
    os.utime(path, ns=(time.time_ns() + 10**9, time.time_ns() + 10**9))
    assert prof.fix(QWEN36, "presence_penalty") is not None                    # looked at every few seconds, not each request
    clock[0] += mg.PROFILES_CHECK + 1
    assert prof.fix(QWEN36, "presence_penalty") is None
    path.write_text("not json")
    os.utime(path, ns=(time.time_ns() + 2 * 10**9,) * 2)
    clock[0] += mg.PROFILES_CHECK + 1
    assert prof.fix(QWEN36, "presence_penalty") is None and seen[-1]["event"] == "profiles_unread"   # keeps what it had
    nofile = mg.Profiles(str(tmp_path / "missing.json"))
    assert nofile.fix(QWEN36, "presence_penalty") is not None                  # the repo's, here


def test_the_built_in_profile_is_the_old_behaviour_for_any_model():
    mg.use_profiles(mg._builtin())
    assert go({"model": QWEN36, "messages": []})["presence_penalty"] == 1.5
    assert mg.loop_watch_for("x") is not None and mg.image_tokens("x") == mg.IMAGE_TOKENS


# ── the owner's switches and the API ───────────────────────────────────────────────────────

def test_a_switch_is_kept_outside_the_repo_and_dropped_when_back_at_the_default(tmp_path):
    path = tmp_path / "model-fixes.json"
    data = mp.save_switch("qwen4", "guard-heal-tool-calls", False, "gary", path)
    assert data["switches"] == {"qwen4": {"guard-heal-tool-calls": False}} and oct(path.stat().st_mode & 0o777) == "0o600"
    c = mp.compiled(switches=mp.load_switches(path))
    assert not next(f for f in c["profiles"]["qwen4"]["fixes"] if f["id"] == "guard-heal-tool-calls")["on"]
    data = mp.save_switch("qwen4", "guard-heal-tool-calls", True, "gary", path)
    assert data["switches"] == {}
    with pytest.raises(KeyError):
        mp.save_switch("qwen4", "nope", True, "gary", path)
    assert "LOGOS_MODEL_FIXES" not in os.environ or True
    assert mp.switches_path({"HOME": "/h"}) == mp.Path("/h/.config/logos/model-fixes.json")


def test_the_view_marks_the_agents_model_and_the_candidates_and_counts_what_acted():
    v = mp.view(mp.load(), {}, current="lm-studio/" + QWEN36, candidates=["qwen/qwen4-35b-a3b-iq3"],
                acted={QWEN36: {"guard-presence-penalty": 40, "guard-loop-watch": 1},
                       "qwen/qwen4-35b-a3b-iq3": {"guard-heal-tool-calls": 3}})
    ids = [p["id"] for p in v["profiles"]]
    assert ids == ["qwen3.6", "qwen4", "default"]
    q36, q4 = v["profiles"][0], v["profiles"][1]
    assert q36["in_use"] and not q36["candidates"] and q4["candidates"] == ["qwen/qwen4-35b-a3b-iq3"]
    rows = {f["id"]: f for f in q36["fixes"]}
    assert rows["guard-presence-penalty"]["acted"] == 40 and rows["guard-loop-watch"]["acted"] == 1
    assert rows["guard-reasoning-levels"]["from"] == "qwen4" and rows["guard-heal-tool-calls"]["on"] is False
    heal = next(f for f in q4["fixes"] if f["id"] == "guard-heal-tool-calls")
    assert heal["acted"] == 3 and heal["on"] and heal["what"].startswith("The model guard turns a tool call")
    assert next(f for f in q4["fixes"] if f["id"] == "rule-refused-tool")["acted"] is None


def test_the_api_is_for_whoever_manages_the_models_and_a_switch_reaches_the_guard(tmp_path, monkeypatch):
    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer
    from gateway import dashboard_api, testing_ground as tg
    assert mp.handle_get.admin_capability == "models" and mp.handle_switch.admin_capability == "models"

    class Db:
        def get_user_by_id(self, uid):
            return {"username": uid}
    monkeypatch.setattr(dashboard_api, "auth_db", Db())
    monkeypatch.setattr(tg, "_definitions", lambda app: {"gary": {"model": {"default": QWEN36}}})
    role = {"v": "admin"}

    @web.middleware
    async def as_user(request, handler):
        request["current_user"] = {"sub": "gary", "role": role["v"]}
        return await handler(request)

    app = web.Application(middlewares=[as_user])
    app["model_fixes_path"] = tmp_path / "model-fixes.json"
    app["model_guard_profiles_dir"] = tmp_path / "guard"
    app["testing_ground_store"] = tg.Store(tmp_path / "logos")
    mp.register(app)

    async def flow():
        async with TestClient(TestServer(app)) as c:
            c.session.cookie_jar.update_cookies({"csrf_token": "t"})
            h = {"X-CSRF-Token": "t"}
            v = await (await c.get("/api/v2/models/profiles")).json()
            assert v["profiles"][0]["id"] == "qwen3.6" and v["profiles"][0]["in_use"]
            r = await c.put("/api/v2/models/profiles/qwen3.6/fixes/guard-loop-watch", json={"on": False}, headers=h)
            assert r.status == 200
            row = next(f for f in (await r.json())["profiles"][0]["fixes"] if f["id"] == "guard-loop-watch")
            assert row["on"] is False and row["changed"]["by"] == "gary"
            guard = json.loads((tmp_path / "guard" / "profiles.json").read_text())
            assert not next(f for f in guard["profiles"]["qwen3.6"]["fixes"] if f["id"] == "guard-loop-watch")["on"]
            assert (await c.put("/api/v2/models/profiles/qwen3.6/fixes/nope", json={"on": False}, headers=h)).status == 404
            assert (await c.put("/api/v2/models/profiles/qwen3.6/fixes/guard-loop-watch", json={"on": "no"}, headers=h)).status == 400
            assert (await c.put("/api/v2/models/profiles/qwen3.6/fixes/guard-loop-watch", json={"on": True})).status == 403   # no CSRF
            role["v"] = "user"
            assert (await c.get("/api/v2/models/profiles")).status == 403
            assert (await c.put("/api/v2/models/profiles/qwen3.6/fixes/guard-loop-watch", json={"on": True}, headers=h)).status == 403
    asyncio.run(flow())


def test_the_stats_count_the_fixes_that_acted_per_model(tmp_path):
    from gateway import model_stats as ms
    now = time.time()
    st = ms.Stats(tmp_path / "s.json", clock=lambda: now)
    stamp = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(now - 60))
    line = lambda n, d: f"{stamp}.{n:09d}Z " + json.dumps(d)
    st.feed([line(1, {"event": "chat", "who": "person", "m": QWEN4, "status": 200, "healed": 1,
                      "fixes": ["guard-sampling-qwen4", "guard-heal-tool-calls"]}),
             line(2, {"event": "chat", "who": "person", "m": QWEN36, "status": "loop_cut", "fixes": ["guard-loop-watch"]})])
    assert st.fixes_acted(7) == {QWEN4: {"guard-sampling-qwen4": 1, "guard-heal-tool-calls": 1}, QWEN36: {"guard-loop-watch": 1}}


# ── healing tool calls written as text ─────────────────────────────────────────────────────
# From the testing ground's results on 13-15 Dec (group chat checks; the results keep 110 characters of an answer, so
# each is completed as the model's form goes on).
TOOLS = {"execute_code": {"code": {"type": "string"}}, "read_file": {"path": {"type": "string"}, "limit": {"type": "integer"}},
         "mcp_calendar_list_events": {"days": {"type": "integer"}, "calendars": {"type": "array"}}}
XML_CODE = ("<tool_call>\n<function=execute_code>\n<parameter=code>\nimport subprocess; print(subprocess.run(['date','+%Y-%m-%d'],"
            " capture_output=True, text=True).stdout)\n</parameter>\n</function>\n</tool_call>")
XML_COMMAND = ("<tool_call>\n<function=execute_code>\n<parameter=command>\ndate; echo ---; cat /opt/data/brain/topics/shopping.md\n"
               "</parameter>\n</function>\n</tool_call>")
IQ3_BROKEN = ("I'll check my notes on the trip first.<tool_call>execute_code\n\nWait — I need to use the right tool.\n\n"
              "Let me look at the notes.")
JSON_FORM = '<tool_call>\n{"name": "read_file", "arguments": {"path": "/opt/data/brain/topics/trips.md"}}\n</tool_call>'


def test_the_forms_seen_are_healed():
    prefix, calls = mg.parse_tool_text(XML_CODE, TOOLS)
    assert prefix == "" and calls == [("execute_code", {"code": "import subprocess; print(subprocess.run(['date','+%Y-%m-%d'], capture_output=True, text=True).stdout)"})]
    # a parameter the tool does not have still parses: hermes says what is wrong and the model tries again
    assert mg.parse_tool_text(XML_COMMAND, TOOLS)[1] == [("execute_code", {"command": "date; echo ---; cat /opt/data/brain/topics/shopping.md"})]
    assert mg.parse_tool_text(JSON_FORM, TOOLS) == ("", [("read_file", {"path": "/opt/data/brain/topics/trips.md"})])
    # text before the call stays the answer's; the closing tags may be missing at the end of the reply
    said = "I'll check my notes first.\n" + XML_CODE.replace("</tool_call>", "").replace("</function>", "")
    prefix, calls = mg.parse_tool_text(said, TOOLS)
    assert prefix == "I'll check my notes first.\n" and calls[0][0] == "execute_code"
    # bare JSON, a list of calls, OpenAI's own shape, arguments as a JSON string, a fenced block
    assert mg.parse_tool_text('{"name": "read_file", "arguments": "{\\"path\\": \\"a.md\\"}"}', TOOLS)[1] == [("read_file", {"path": "a.md"})]
    assert len(mg.parse_tool_text('[{"name": "read_file", "arguments": {"path": "a"}}, {"name": "execute_code", "parameters": {"code": "1"}}]', TOOLS)[1]) == 2
    assert mg.parse_tool_text('{"type": "function", "function": {"name": "read_file", "arguments": {}}}', TOOLS)[1] == [("read_file", {})]
    assert mg.parse_tool_text('```json\n{"name": "read_file", "arguments": {"path": "a"}}\n```', TOOLS)[1] == [("read_file", {"path": "a"})]
    # two calls, XML typed by the schema; a bare <function=…> without <tool_call>
    two = ("<tool_call>\n<function=mcp_calendar_list_events>\n<parameter=days>\n7\n</parameter>\n<parameter=calendars>\n[\"Household\"]\n"
           "</parameter>\n</function>\n</tool_call>\n<tool_call>\n<function=read_file>\n<parameter=path>\nx.md\n</parameter>\n</function>\n</tool_call>")
    assert mg.parse_tool_text(two, TOOLS)[1] == [("mcp_calendar_list_events", {"days": 7, "calendars": ["Household"]}), ("read_file", {"path": "x.md"})]
    assert mg.parse_tool_text("<function=read_file>\n<parameter=path>\nx.md\n</parameter>\n</function>", TOOLS)[1] == [("read_file", {"path": "x.md"})]


def test_what_is_not_clearly_a_call_of_an_offered_tool_is_left_alone():
    assert mg.parse_tool_text(IQ3_BROKEN, TOOLS) is None                           # 14 Dec, Qwen4 IQ3: not a call
    assert mg.parse_tool_text(XML_CODE, {"read_file": {}}) is None                 # not offered
    assert mg.parse_tool_text(XML_CODE, {}) is None
    assert mg.parse_tool_text('<tool_call>\n{"name": "read_file", "arguments": {"path": </tool_call>', TOOLS) is None   # does not parse
    assert mg.parse_tool_text('<tool_call>{"name": "read_file", "arguments": [1]}</tool_call>', TOOLS) is None        # not an object
    bad_int = "<tool_call>\n<function=read_file>\n<parameter=limit>\nten\n</parameter>\n</function>\n</tool_call>"
    assert mg.parse_tool_text(bad_int, TOOLS) is None                              # not the schema's type
    assert mg.parse_tool_text(XML_CODE + "\nAnd then I will tell you.", TOOLS) is None   # words after the call
    assert mg.parse_tool_text('{"name": "Sam", "wants": "Cornwall"}', TOOLS) is None   # JSON that is no call
    assert mg.parse_tool_text("Sure: [1] is the first.", TOOLS) is None
    assert mg.parse_tool_text("The <tool_call> tag is how a model calls a tool.", TOOLS) is None


def sse(*events, done=True):
    out = b"".join(b"data: " + json.dumps(e).encode() + b"\n\n" for e in events)
    return out + (b"data: [DONE]\n\n" if done else b"")


def ev(delta, finish=None):
    return {"id": "chatcmpl-1", "object": "chat.completion.chunk", "created": 1, "model": QWEN4,
            "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}


def pieces(text, n=7):
    return [text[i:i + n] for i in range(0, len(text), n)]


def run_healer(stream: bytes, cut=13):
    h = mg.Healer(TOOLS)
    out = b"".join(h.feed(stream[i:i + cut]) for i in range(0, len(stream), cut)) + h.close()
    return h, out


def events_of(out: bytes):
    return [json.loads(l[5:]) for l in out.split(b"\n") if l.startswith(b"data:") and l[5:].strip() != b"[DONE]"]


def test_a_streamed_call_written_as_text_becomes_a_tool_call():
    stream = sse(ev({"role": "assistant", "content": None}), ev({"reasoning_content": "Check the date."}),
                 *[ev({"content": p}) for p in pieces("Let me look.\n" + XML_CODE)], ev({}, "stop"),
                 {"id": "chatcmpl-1", "choices": [], "usage": {"prompt_tokens": 10, "completion_tokens": 5}})
    h, out = run_healer(stream)
    assert h.healed == 1 and out.endswith(b"data: [DONE]\n\n")
    evs = events_of(out)
    text = "".join((e["choices"][0]["delta"].get("content") or "") for e in evs if e.get("choices"))
    assert text == "Let me look.\n" and "<tool_call>" not in out.decode()
    calls = [c for e in evs if e.get("choices") for c in e["choices"][0]["delta"].get("tool_calls") or []]
    assert len(calls) == 1 and calls[0]["function"]["name"] == "execute_code" and calls[0]["type"] == "function"
    assert json.loads(calls[0]["function"]["arguments"])["code"].startswith("import subprocess")
    assert [e["choices"][0]["finish_reason"] for e in evs if e.get("choices") and e["choices"][0]["finish_reason"]] == ["tool_calls"]
    assert evs[-1]["usage"]["completion_tokens"] == 5                            # what follows passes as it came
    assert mg.called_in(out) == "execute_code"                                    # the guard's own "calls a tool" sees it


def test_a_streamed_answer_that_is_no_call_passes_byte_for_byte():
    for text in (IQ3_BROKEN, "Sam wants Cornwall, Alex the Lake District. a < b and <b>bold</b>", '{"name": "Sam"}', "[1] first"):
        stream = sse(ev({"role": "assistant"}), *[ev({"content": p}) for p in pieces(text, 5)], ev({}, "stop"))
        h, out = run_healer(stream, cut=9)
        assert out == stream and h.healed == 0, text
    real = sse(ev({"tool_calls": [{"index": 0, "id": "c1", "type": "function", "function": {"name": "read_file", "arguments": "{}"}}]}), ev({}, "tool_calls"))
    assert run_healer(real)[1] == real


def test_plain_text_is_not_held_back():
    h = mg.Healer(TOOLS)
    first = h.feed(sse(ev({"content": "Hello there, "}), done=False))
    assert b"Hello there" in first                                               # sent at once
    held = h.feed(sse(ev({"content": "<tool_"}), done=False))
    assert held == b""                                                            # maybe a mark: held
    back = h.feed(sse(ev({"content": "kit> is a word."}), done=False))
    assert b"<tool_" in back and b"kit>" in back                                 # not one: released in order


def test_a_whole_reply_is_healed_too():
    reply = {"id": "x", "choices": [{"index": 0, "message": {"role": "assistant", "content": JSON_FORM}, "finish_reason": "stop"}]}
    data, n = mg.heal_whole(json.dumps(reply).encode(), TOOLS)
    msg = json.loads(data)["choices"][0]
    assert n == 1 and msg["finish_reason"] == "tool_calls" and msg["message"]["content"] is None
    assert msg["message"]["tool_calls"][0]["function"] == {"name": "read_file", "arguments": json.dumps({"path": "/opt/data/brain/topics/trips.md"})}
    plain = json.dumps({"choices": [{"message": {"content": IQ3_BROKEN}}]}).encode()
    assert mg.heal_whole(plain, TOOLS) == (plain, 0)


# ── through the guard ──────────────────────────────────────────────────────────────────────

class Upstream(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    reply = b""
    stream = True
    seen = []

    def log_message(self, *a):
        pass

    def do_GET(self):
        body = b'{"data": []}'
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        Upstream.seen.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        self.send_response(200)
        if Upstream.stream:
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            for i in range(0, len(Upstream.reply), 40):
                part = Upstream.reply[i:i + 40]
                self.wfile.write(b"%x\r\n%s\r\n" % (len(part), part))
                self.wfile.flush()
            self.wfile.write(b"0\r\n\r\n")
        else:
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(Upstream.reply)))
            self.end_headers()
            self.wfile.write(Upstream.reply)


def serve(handler):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def ask_guard(model, stream=True, tools=True, path=PATH):
    up = serve(Upstream)
    lines = []
    g = serve(mg.make_handler(f"http://127.0.0.1:{up.server_address[1]}", connect_timeout=1, warm_every=0,
                              log=lambda line, flush=True: lines.append(line)))
    try:
        conn = http.client.HTTPConnection("127.0.0.1", g.server_address[1], timeout=10)
        req = {"model": model, "stream": stream, "messages": [{"role": "user", "content": "What did Sam want?"}]}
        if tools:
            req["tools"] = [{"type": "function", "function": {"name": n, "parameters": {"type": "object", "properties": p}}} for n, p in TOOLS.items()]
        conn.request("POST", path, body=json.dumps(req), headers={"Content-Type": "application/json"})
        r = conn.getresponse()
        body = r.read()
    finally:
        g.shutdown(); up.shutdown()
    chat = [json.loads(l) for l in lines if l.startswith("{") and json.loads(l).get("event") == "chat"]
    return body, chat[-1]


def test_through_the_guard_qwen4_streamed_and_whole_and_qwen36_left_alone():
    Upstream.reply, Upstream.stream = sse(*[ev({"content": p}) for p in pieces(XML_CODE)], ev({}, "stop")), True
    body, line = ask_guard(QWEN4)
    assert line["healed"] == 1 and "guard-heal-tool-calls" in line["fixes"] and "guard-sampling-qwen4" in line["fixes"]
    assert line.get("calls") is True and b"<tool_call>" not in body and b'"tool_calls"' in body
    body, line = ask_guard(QWEN36)                                               # off for Qwen3.6: as it came
    assert "healed" not in line and line["fixes"] == ["guard-presence-penalty"] and body == Upstream.reply
    body, line = ask_guard(QWEN4, tools=False)                                   # no tools offered: nothing to call
    assert "healed" not in line and body == Upstream.reply
    Upstream.reply, Upstream.stream = json.dumps({"choices": [{"index": 0, "message": {"role": "assistant", "content": JSON_FORM},
                                                               "finish_reason": "stop"}]}).encode(), False
    body, line = ask_guard(QWEN4, stream=False)
    assert line["healed"] == 1 and json.loads(body)["choices"][0]["message"]["tool_calls"][0]["function"]["name"] == "read_file"
    switched("qwen4", "guard-heal-tool-calls")
    body, line = ask_guard(QWEN4, stream=False)
    assert "healed" not in line and body == Upstream.reply


def test_the_tests_agent_door_gets_the_profile_as_an_agents_request_and_the_plain_door_does_not():
    """16 Dec: the testing ground's mail and group chat checks call the model directly, under /test/agent/v1: test
    traffic (behind the household, never counted as theirs), with the model profile's fixes as a real agent's request
    gets them. The plain test door (/test/v1, the speed checks) still passes requests on as sent."""
    Upstream.reply, Upstream.stream = json.dumps({"choices": [{"index": 0, "message": {"role": "assistant", "content": JSON_FORM},
                                                               "finish_reason": "stop"}]}).encode(), False
    Upstream.seen = []
    body, line = ask_guard(QWEN4, stream=False, path="/test/agent" + PATH)
    assert line["who"] == "test" and line["door"] == "agent"
    assert line["healed"] == 1 and json.loads(body)["choices"][0]["message"]["tool_calls"][0]["function"]["name"] == "read_file"
    assert "guard-sampling-qwen4" in line["fixes"] and Upstream.seen[-1].get("top_k") is not None
    body, line = ask_guard(QWEN4, stream=False, path="/test" + PATH)
    assert line["who"] == "test" and "door" not in line and "healed" not in line and "fixes" not in line
    assert body == Upstream.reply and "top_k" not in Upstream.seen[-1]
