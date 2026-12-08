"""logos-thread-memory and thread_summaries.py (8 Dec): a thread keeps its history across days."""
import asyncio
import importlib.util
import json
import sqlite3
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


sys.path.insert(0, str(ROOT / "infra" / "agent-plugins"))
tm = load("logos_thread_memory", ROOT / "infra/agent-plugins/logos-thread-memory/__init__.py")
ts = load("thread_summaries", ROOT / "infra/agent-jobs/thread_summaries.py")
KEY = "agent:main:matrix:dm:!room:$thread"


def make_db(home):
    db = sqlite3.connect(home / "state.db")
    db.execute("CREATE TABLE sessions (id TEXT, session_key TEXT, thread_id TEXT, started_at REAL)")
    db.execute("CREATE TABLE messages (id INTEGER PRIMARY KEY, session_id TEXT, role TEXT, content TEXT, timestamp REAL)")
    db.execute("INSERT INTO sessions VALUES ('old', ?, '$thread', 100)", (KEY,))
    db.execute("INSERT INTO sessions VALUES ('new', ?, '$thread', 10000)", (KEY,))
    db.execute("INSERT INTO sessions VALUES ('main', 'agent:main:matrix:dm:!room', NULL, 50)")
    for i, (role, text) in enumerate([("user", "We are on unit 1; mark each answer and count the words exactly."),
                                      ("assistant", "Understood."), ("user", "Here is Q1."), ("assistant", "Q1: 280 words.")]):
        db.execute("INSERT INTO messages (session_id, role, content, timestamp) VALUES ('old', ?, ?, ?)", (role, text, 200 + i))
    db.execute("INSERT INTO messages (session_id, role, content, timestamp) VALUES ('old', 'tool', 'x', 205)")
    db.execute("INSERT INTO messages (session_id, role, content, timestamp) VALUES ('new', 'user', 'my new version for Q1', 10001)")
    db.commit()
    db.close()


def test_a_thread_that_started_afresh_is_given_what_came_before(tmp_path):
    make_db(tmp_path)
    (tmp_path / "thread-summaries.json").write_text(json.dumps({KEY: {"summary": "Topic: the course, unit 1."}}))
    out = tm.remind(session_id="new", home=str(tmp_path))["context"]
    assert "Topic: the course, unit 1." in out and "count the words exactly" in out and "- You: Q1: 280 words." in out
    assert "my new version" not in out                      # this conversation's own messages are not repeated
    assert tm.remind(session_id="old", home=str(tmp_path)) is None     # the thread's first conversation
    assert tm.remind(session_id="main", home=str(tmp_path)) is None    # not a thread


def test_the_daily_reset_leaves_threads_alone():
    seen = []

    async def fake_reset(event, gateway, session_store, session_key=None, **extra):
        seen.append(event)

    tm._reset = fake_reset
    thread = SimpleNamespace(source=SimpleNamespace(thread_id="$t"))
    main = SimpleNamespace(source=SimpleNamespace(thread_id=None))
    asyncio.run(tm.reset_unless_thread(thread, None, object()))
    asyncio.run(tm.reset_unless_thread(main, None, object()))
    assert seen == [main]


def test_a_quiet_thread_is_summarised_once(tmp_path, monkeypatch):
    make_db(tmp_path)
    (tmp_path / "config.yaml").write_text("model:\n  default: m\n  base_url: http://x/v1\n  key_env: K\nagent:\n  a: 1\n")
    (tmp_path / ".env").write_text("K=secret\n")
    monkeypatch.setattr(ts, "HOME", str(tmp_path))
    monkeypatch.setattr(ts, "OUT", str(tmp_path / "thread-summaries.json"))
    asked = []
    monkeypatch.setattr(ts, "ask", lambda base, model, key, body: asked.append((base, model, key, body)) or "Topic: the course.")
    ts.main(now=10001 + 30)                   # active a moment ago: not yet
    assert asked == []
    ts.main(now=10001 + 3700)
    assert len(asked) == 1 and asked[0][:3] == ("http://x/v1", "m", "secret") and "my new version for Q1" in asked[0][3]
    saved = json.loads((tmp_path / "thread-summaries.json").read_text())[KEY]
    assert saved["summary"] == "Topic: the course." and saved["upto"] == 10001
    ts.main(now=10001 + 7400)                 # nothing new since
    assert len(asked) == 1


def test_a_long_thread_keeps_its_last_summary_and_the_newest_messages():
    msgs = [("user", "x" * 3000, 1000 + i) for i in range(40)]
    body = ts.transcript(msgs, "Earlier: the plan.")
    assert body.startswith("(Earlier part, summarised before: Earlier: the plan.)") and len(body) <= ts.MAX_CHARS + 400
