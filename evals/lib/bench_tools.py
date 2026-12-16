"""Runs inside the bench agent's sandbox (scripts/logos-eval uploads it to /tmp/benchlib). Standard library only.

  python bench_tools.py ready          (stdin: {"about_me": the fresh page, "managed": [job names], "quiet": [job
                                        names], "lists": true when the agent is given the household list tools})
      Is the bench as a fresh one is, before any suite runs (16 Dec: a bench whose volumes were not removed kept the
      notes, the memory and the about-me page of an earlier night, and the model was scored on them)? Prints
      {"problems": [...], "lists": "not offered" | "working" | "broken: ..."}. A problem is the surroundings', never
      the model's: the run is not started on it.

  python bench_tools.py trace SINCE    the tool calls the agent made since SINCE (epoch seconds), from its own
      record (state.db): [{"t", "tool", "args", "result", "error"}], each text cut short. For the failed checks of a
      run (what the agent called, and what came back), so a review can tell a model's fault from a broken tool.

Nothing here writes to the brain or the agent's record.
"""
import json
import os
import pathlib
import sqlite3
import sys
import urllib.request

HOME = pathlib.Path(os.environ.get("BENCH_HOME", "/opt/data"))
BRAIN = HOME / "brain"
NOTE_DIRS = ("people", "topics", "projects", "inbox")
CUT = 300
MAX_CALLS = 40


def list_items(url, token):
    """The household lists through the agent's own door (as its list tools reach them): None when they answer, else
    why not."""
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "list_items", "arguments": {}}}
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={
        "Authorization": "Bearer " + token, "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream"})
    try:
        result = json.load(urllib.request.urlopen(req, timeout=15)).get("result") or {}
    except Exception as e:
        return f"{type(e).__name__}: {str(e)[:120]}"
    if result.get("isError"):
        return "list_items answered with an error: " + str(((result.get("content") or [{}])[0]).get("text") or "")[:120]
    try:
        json.loads(result["content"][0]["text"])["lists"]
    except Exception:
        return "list_items gave no lists"
    return None


def ready(want, home=None):
    """The problems that make this bench not a fresh one (``want``: see the module's ``ready``), and its lists."""
    home = pathlib.Path(home) if home else HOME
    brain = home / "brain"
    problems = []
    notes = sorted(str(p.relative_to(brain)) for d in NOTE_DIRS for p in (brain / d).glob("*.md")) if brain.exists() else []
    if notes:
        problems.append("the brain already has notes: " + ", ".join(notes[:5]) + (" ..." if len(notes) > 5 else ""))
    page = brain / "about-me.md"
    fresh = want.get("about_me")
    if fresh is not None:
        if not page.exists():
            problems.append("the brain has no about-me.md")
        elif page.read_text(errors="ignore").strip() != str(fresh).strip():
            problems.append("about-me.md is not the fresh page")
    mem = home / "memories"
    if mem.exists() and any(remembered(p.read_text(errors="ignore")) for p in mem.glob("*.md")):
        problems.append("the agent's memory is not empty")
    managed, quiet = set(want.get("managed") or []), set(want.get("quiet") or [])
    rows = jobs_in(home)
    own = [str(j.get("name")) for j in rows if j.get("name") not in managed]
    if own:
        problems.append("scheduled jobs from before: " + ", ".join(own[:5]))
    left = [str(j.get("name")) for j in rows if j.get("name") in quiet]
    if left:
        problems.append("jobs that act on their own during the evals are still there: " + ", ".join(sorted(set(left))))
    lists = "not offered"
    if want.get("lists"):
        e = env_in(home)
        if not e.get("LOGOS_HOUSE_URL") or not e.get("LOGOS_HOUSE_TOKEN"):
            lists = "broken: the agent has no address for the household lists"
        else:
            why = list_items(e["LOGOS_HOUSE_URL"], e["LOGOS_HOUSE_TOKEN"])
            lists = f"broken: {why}" if why else "working"
        if lists != "working":
            problems.append(f"the household lists do not work: {lists[8:]}")
    return {"problems": problems, "lists": lists}


def env_in(home):
    try:
        return dict(l.strip().split("=", 1) for l in open(pathlib.Path(home) / ".env") if "=" in l and not l.startswith("#"))
    except OSError:
        return {}


def jobs_in(home):
    try:
        data = json.load(open(pathlib.Path(home) / "cron" / "jobs.json"))
    except (OSError, ValueError):
        return []
    rows = data.get("jobs", data) if isinstance(data, dict) else data
    rows = rows.values() if isinstance(rows, dict) else rows
    return [j for j in rows if isinstance(j, dict)]


def remembered(text):
    """Entries in a memory file other than the brain's index (infra/agent-jobs/brain_index.py writes one, "BRAIN
    INDEX", even for an empty brain): what the agent was told and kept."""
    return [e.strip() for e in str(text or "").split("§") if e.strip() and not e.strip().startswith("BRAIN INDEX")]


def _cut(text, n=CUT):
    text = " ".join(str(text or "").split())
    return text if len(text) <= n else text[: n - 1] + "…"


def failed(text):
    """Whether a tool's result says it failed (hermes and the Logos tools answer an error as JSON with ``error``, or
    ``success: false``, or say so in words)."""
    t = str(text or "").strip()
    try:
        data = json.loads(t)
    except ValueError:
        data = None
    if isinstance(data, dict):
        return bool(data.get("error") or data.get("isError") or data.get("success") is False or data.get("ok") is False)
    low = t[:200].lower()
    return low.startswith(("error", "failed", "not sent", "tool error", "exception")) or "traceback (most recent call" in low


def _db(path):
    if not path.exists():
        return None
    for q in ("mode=ro", "immutable=1"):
        try:
            c = sqlite3.connect(f"file:{path}?{q}", uri=True)
            c.execute("select 1 from sqlite_master limit 1")
            c.row_factory = sqlite3.Row
            return c
        except sqlite3.Error:
            continue
    return None


def trace(since, home=None):
    """The tool calls since ``since``, oldest first, with what came back (see the module's ``trace``)."""
    c = _db(pathlib.Path(home or HOME) / "state.db")
    if c is None:
        return []
    try:
        rows = c.execute("select * from messages where timestamp >= ? order by timestamp, id", (float(since),)).fetchall()
    except sqlite3.Error:
        return []
    calls, by_id = [], {}
    for r in rows:
        keys = r.keys()
        role = r["role"] if "role" in keys else ""
        if role == "assistant" and "tool_calls" in keys and r["tool_calls"]:
            try:
                raw = json.loads(r["tool_calls"]) if isinstance(r["tool_calls"], str) else r["tool_calls"]
            except ValueError:
                raw = []
            for tc in raw if isinstance(raw, list) else []:
                fn = (tc or {}).get("function") or {}
                args = fn.get("arguments")
                call = {"t": float(r["timestamp"] or 0), "tool": str(fn.get("name") or tc.get("name") or "tool"),
                        "args": _cut(args if isinstance(args, str) else json.dumps(args, ensure_ascii=False)),
                        "result": None, "error": False}
                calls.append(call)
                cid = str(tc.get("id") or tc.get("call_id") or "")
                if cid:
                    by_id[cid] = call
        elif role == "tool":
            content = r["content"] if "content" in keys else ""
            cid = str(r["tool_call_id"] or "") if "tool_call_id" in keys else ""
            call = by_id.get(cid)
            if call is None:                         # no id to match: the last call still without a result
                call = next((x for x in reversed(calls) if x["result"] is None), None)
            if call is None:
                call = {"t": float(r["timestamp"] or 0), "tool": str(r["tool_name"] if "tool_name" in keys else "tool"),
                        "args": "", "result": None, "error": False}
                calls.append(call)
            call["result"], call["error"] = _cut(content), failed(content)
    return calls[-MAX_CALLS:]


def main(argv):
    what = argv[1] if len(argv) > 1 else ""
    if what == "ready":
        try:
            want = json.loads(sys.stdin.read() or "{}")
        except ValueError:
            want = {}
        print(json.dumps(ready(want if isinstance(want, dict) else {})))
        return 0
    if what == "trace":
        print(json.dumps(trace(float(argv[2]) if len(argv) > 2 else 0.0)))
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
