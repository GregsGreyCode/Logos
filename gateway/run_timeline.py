"""S6.6 Activity timeline: each agent's recent runs, as times, kinds and outcomes only.

A run is one piece of work: a chat reply, a scheduled job, a noticeboard check, a question to the house speaker.
For each one the timeline shows when it started, how long it took, what kind of run it was, how it ended (done,
failed, queued until the AI computer is back, stopped, missed, still working) and how many tools it used.

6 Dec: a request at the house speaker, and a chat message Logos answered itself, also say what handled them (Logos's
fixed commands, or the agent) and open to their stages in order. That comes from Logos's own record of each request
(gateway/request_record.py: fixed words and numbers, never what was said), joined to these runs by
``request_record.with_runs`` so a spoken request the agent took is still one row.

30 Nov: times, kind and outcome only. No message, no prompt, no tool arguments: the household admin sees
every agent's timeline, and must not read anyone's conversations through it. Then (30 Nov, "both"): the count in the
row, and which tools in plain words ("calendar, mail, web search") when you open one of your own runs. So the reader
below never lets a word of a message out of the agent's volume:

- it runs in a short-lived helper container (no network, the agent's home volume mounted read-only), like
  gateway/agent_stats.py;
- from hermes's ``state.db`` it selects, per message, only the role, the time, *whether* it has text, how many tool
  calls it asked for and, for each, the tool in words from :data:`TOOL_WORDS` (a tool it does not know is spelled out
  from its own name, "todo_write" as "todo write"; never what it was asked or answered), its finish reason (one of a few known words) and *whether* it says
  the AI computer was off;
  from a session only its id, where it came from and the Matrix name of who it is with (to decide who may see it);
- from ``cron/executions.db`` each run's job, status and times, and *whether* its error was the AI computer being off
  or Logos stopping it (it went round in circles, or ran out of steps: one fixed word);
  from ``cron/jobs.json`` each job's name and whether it uses the model; from ``waitlist.json`` which conversations
  wait for the AI computer, and from ``.rerun_after_outage`` which failed jobs were already run again.

:func:`build` turns that into runs; :func:`view` decides, for one person, which runs they see and what each says.
"""
from __future__ import annotations

import importlib.util
import json
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional

from gateway import outage_rules as _rules

MAX_DAYS = 30                # the longest range the Activity dashboard shows (it compares it with the one before)
READ_MAX_DAYS = 60           # how far back one read may go (gateway/activity_history.py keeps the rest)
CACHE_SECONDS = 60
WORKING_SECONDS = 15 * 60    # an unanswered turn older than this did not finish (as dashboard_api.ACTIVITY_WINDOW_SECONDS)
SAME_REQUEST_SECONDS = 120   # messages sent this close together, before any answer, are one request (photos and words)
MATCH_SECONDS = 180         # a scheduled run and its hermes session start within this of each other
FINISH_WORDS = ("stop", "length", "tool_calls", "content_filter", "error", "incomplete")
NOTICEBOARD_JOBS = ("noticeboard-check", "noticeboard-urgent")
OUTCOMES = ("done", "failed", "queued", "stopped", "missed", "working", "skipped")   # skipped: a request not answered, by design
LOGOS_SOURCE = "logos"       # a row from a request's record (gateway/request_record.py SOURCE), not from hermes's sessions
# Tools in words, for "Used: …" (exact names, then the start of an MCP server's tools: hermes names them mcp_<server>_<tool>).
# Anything else is spelled out in words from its own name (30 Nov: "a tool" said nothing): "todo_write" -> "todo write",
# "mcp_weather_get_forecast" -> "weather: get forecast". Names are shown only on the viewer's own runs.
TOOL_WORDS = {
    "web_search": "web search", "x_search": "web search", "web_extract": "web pages", "browser_exec": "browser",
    "browser_cdp": "browser", "browser_dialog": "browser", "browser_vault": "browser", "terminal": "commands",
    "process_manage": "commands", "execute_code": "commands", "read_terminal": "commands", "close_terminal": "commands",
    "read_file": "files", "write_file": "files", "patch": "files", "search_files": "files", "memory": "memory",
    "session_search": "past chats", "skill_view": "skills", "skills_list": "skills", "skill_manage": "skills",
    "cronjob": "routines", "cronjob_manage": "routines", "todo": "to-do list", "todo_list": "to-do list",
    "clarify": "a question to you", "delegate_task": "a helper", "vision_analyze": "images", "video_analyze": "video",
    "image_generate": "image maker", "text_to_speech": "speech", "send_message": "messages", "react_to_message": "reactions",
    "vault_search": "vault search", "say_on_speaker": "speaker", "set_my_name": "its name", "my_morning": "briefing settings",
    "add_calendar": "calendar", "change_calendar": "calendar", "setup_status": "set-up", "spotify_setup": "Spotify set-up",
    "voice_transcripts": "voice notes", "find_table": "restaurant tables", "mcp_logos_web_find_table": "restaurant tables", "find_product": "shops", "mcp_logos_web_find_product": "shops", "skills_library_search": "shared skills", "skills_library_take": "shared skills", "skills_library_want": "shared skills", "skills_store_search": "skill store", "skills_store_request": "skill store",
}
TOOL_PREFIXES = {
    "mcp_calendar_": "calendar", "mcp_mail_": "mail", "mcp_noticeboard_": "noticeboard", "mcp_house_": "home",
    "mcp_homelab_alerts_": "homelab alerts", "mcp_advisor_": "Claude Advisor", "mcp_logos_web_": "web reader",
}
OTHER_TOOL = "a tool"
# What an agent is doing while it uses a tool, for the chat's "… is thinking" line (9 Dec; :func:`doing_words`): by the
# tool's kind above, with the few tools that deserve their own words first. A tool with no words here says nothing.
DOING_KINDS = {
    "web search": "searching the web", "restaurant tables": "looking for a table", "shops": "looking in shops", "web pages": "reading a page", "browser": "using the browser",
    "commands": "running a command", "files": "working with its files", "memory": "checking its memory",
    "past chats": "looking through past chats", "skills": "reading its skills", "routines": "looking at routines",
    "to-do list": "updating its to-do list", "a helper": "asking a helper", "images": "looking at a picture",
    "video": "looking at a video", "image maker": "making a picture", "vault search": "searching its notes",
    "speaker": "speaking at the house speaker", "voice notes": "reading voice notes",
    "shared skills": "looking at shared skills", "skill store": "looking at the skill store",
    "calendar": "checking the calendar", "mail": "reading email", "noticeboard": "checking the noticeboard",
    "home": "checking the house", "homelab alerts": "checking the homelab alerts", "Claude Advisor": "asking Claude Advisor",
}
_LISTS = ("add_items", "change_item", "create_list", "delete_list", "list_items", "move_item", "move_list",
          "remove_items", "tick_items")
DOING_TOOLS = {
    **{f"mcp_{s}_search_web": "searching the web" for s in ("logos_web", "web")},
    **{f"mcp_{s}_read_page": "reading a page" for s in ("logos_web", "web")},
    **{f"mcp_{s}_weather": "checking the weather" for s in ("logos_web", "web")},
    **{f"mcp_logos_web_{t}": "reading the documents" for t in ("list_docs", "read_doc", "search_docs")},
    "mcp_logos_web_recent_changes": "reading what changed in Logos",
    "mcp_logos_web_add_private_name": "", "mcp_logos_web_file_request": "",
    **{f"mcp_house_{t}": "checking the lists" for t in _LISTS},
    **{f"mcp_calendar_{t}": "updating the calendar" for t in (
        "add_event", "update_event", "cancel_event", "propose_event", "accept_draft", "discard_draft", "undo_draft",
        "add_birthday", "change_birthday", "remove_birthday", "add_anniversary", "change_anniversary",
        "remove_anniversary", "set_kind", "protect_rest")},
    "mcp_mail_mail_search": "searching email", "mcp_mail_mail_no_reply": "setting an email aside", "mcp_mail_mail_save_draft": "writing an email draft",
    "mcp_noticeboard_send_message": "writing on the noticeboard",
    "write_file": "writing a file", "patch": "writing a file", "read_file": "reading a file",
    "search_files": "searching its files", "session_search": "searching past chats",
    "music": "seeing to the music",
    "set_timer": "setting a timer", "list_timers": "checking the timers", "cancel_timer": "cancelling a timer",
    **{t: "looking at routines" for t in ("list_routines", "routine_options", "create_routine", "change_routine", "delete_routine")},
    "homelab_actions": "checking the homelab", "homelab_run": "working on the homelab",
    # said by nothing: the chat itself shows these, or they are housekeeping
    "clarify": "", "send_message": "", "react_to_message": "", "set_my_name": "", "my_morning": "", "setup_status": "",
    "spotify_setup": "", "text_to_speech": "", "add_calendar": "", "change_calendar": "",
}


def doing_words(name) -> str:
    """What an agent is doing while it uses the tool called ``name``, in a few plain words ("checking the calendar");
    "" for a tool with no words of its own (never the tool's name: a raw name tells a person nothing)."""
    name = str(name or "")[:80]
    while "__" in name:                     # hermes writes mcp__<server>__<tool> as well as mcp_<server>_<tool>
        name = name.replace("__", "_")
    if name in DOING_TOOLS:
        return DOING_TOOLS[name]
    kind = TOOL_WORDS.get(name) or next((w for p, w in TOOL_PREFIXES.items() if name.startswith(p)), "")
    return DOING_KINDS.get(kind, "")
# A failed job Logos stopped (infra/agent-plugins/logos-job-limits, 7 Dec), found by these words in its error.
STOPPED = (("loop", "went round in circles"), ("cap", "ran out of steps"))

# The reader. Python in the agent's own image; prints one JSON object. Nothing in it reads a message's content
# into Python: the SQL turns it into yes/no answers first (tested: tests/unit/test_run_timeline.py).
READER = r'''
import json, os, sqlite3, sys
from datetime import datetime
H = os.environ.get("HERMES_HOME") or "/opt/data"
SINCE = float(sys.argv[1])
WORDS, PREFIXES, OTHER = json.loads(sys.argv[2]) if len(sys.argv) > 2 else ({}, {}, "a tool")
def word(name):
    name = str(name or "")
    while "__" in name: name = name.replace("__", "_")     # hermes also writes mcp__<server>__<tool> (9 Dec)
    if name in WORDS: return WORDS[name]
    known = next((w for p, w in PREFIXES.items() if name.startswith(p)), None)
    if known: return known
    return spell(name) or OTHER
def spell(name):
    # A tool's own name in words: letters, digits and separators only, short; an MCP tool as "server: what".
    n = "".join(ch for ch in name.lower() if ch.isalnum() or ch in "_-.")[:48]
    if n.startswith("mcp_"):
        server, _, tool = n[4:].partition("_")
        return (server.replace("-", " ") + (": " + tool.replace("_", " ").replace("-", " ") if tool else "")).strip()[:40]
    return " ".join(n.replace("-", "_").replace(".", "_").split("_")).strip()[:40]
# Marks to find, not words shown (gateway/outage_rules.py MARKS): why a reply or a job could not get the model.
MARKS, TIMEOUT, NOT_TIMEOUT = __MARKS__, __TIMEOUT__, __NOT_TIMEOUT__
WHYS = list(MARKS)                # "off", "testing", "busy": a row's ``off`` is 1, 2, 3 in that order (0: none of them)
OFF = tuple(m for why in WHYS for m in MARKS[why])
def reason(detail):
    text = str(detail or "")
    for why in WHYS:
        if any(m in text for m in MARKS[why]): return why
    low = text.lower()
    if any(m in low for m in NOT_TIMEOUT): return ""
    return "timeout" if any(m in low for m in TIMEOUT) else ""
STOPPED = __STOPPED__   # why Logos stopped a job: the fixed words its plugin writes (logos-job-limits EVIDENCE)
FINISH = ("stop", "length", "tool_calls", "content_filter", "error", "incomplete")
def at(s):
    try: return datetime.fromisoformat(str(s)).timestamp()
    except Exception: return 0.0
def db(name):
    path = os.path.join(H, name)
    if not os.path.exists(path): return None
    # Read-only: the live file (with what is still in its write-ahead log) when SQLite can share it, else as it is on disk.
    for q in ("mode=ro", "immutable=1"):
        try:
            c = sqlite3.connect(f"file:{path}?{q}", uri=True); c.execute("select 1 from sqlite_master limit 1"); return c
        except sqlite3.Error:
            pass
    return None
def off_sql(col):
    # 0, or which kind of "could not get the model" the text carries (1 off, 2 being tested, 3 busy): never the text
    return "(case " + " ".join("when " + " or ".join(f"instr(coalesce({col}, ''), ?) > 0" for _ in MARKS[why]) + f" then {n + 1}"
                               for n, why in enumerate(WHYS)) + " else 0 end)"
out = {"sessions": {}, "messages": {}, "executions": [], "jobs": {}, "waiting": [], "rerun": []}
c = db("state.db")
if c:
    for sid, source, uid, started, ended in c.execute(
            "select id, source, user_id, started_at, ended_at from sessions where id in "
            "(select distinct session_id from messages where timestamp >= ?)", (SINCE,)):
        u = str(uid or "")
        who = u[1:].split(":", 1)[0] if u.startswith("@") and ":" in u else ""
        out["sessions"][str(sid)] = {"source": str(source or ""), "who": who, "started": float(started or 0)}
    # A tool call's name only (SQLite's JSON functions): its arguments never reach Python.
    names = ("case when json_valid(tool_calls) and json_type(tool_calls) = 'array' then (select json_group_array("
             "coalesce(json_extract(value, '$.function.name'), json_extract(value, '$.name'), '')) from json_each(tool_calls)) end")
    q = ("select session_id, role, timestamp, trim(coalesce(content, '')) != '', " + names + ", finish_reason, " + off_sql("content") +
         " from messages where timestamp >= ? and role in ('user', 'assistant', 'tool') order by timestamp, id")
    for sid, role, ts, has_text, called, finish, off in c.execute(q, OFF + (SINCE,)):
        if str(sid) not in out["sessions"]: continue
        try: used = [word(n) for n in json.loads(called)] if called else []
        except Exception: used = []
        out["messages"].setdefault(str(sid), []).append([role, float(ts), int(bool(has_text)), len(used), finish if finish in FINISH else "",
                                                          int(off or 0), used])
e = db(os.path.join("cron", "executions.db"))
if e:
    day = datetime.fromtimestamp(SINCE - 86400).strftime("%Y-%m-%d")
    # Why Logos stopped a job (logos-job-limits EVIDENCE): a fixed word, never the error itself.
    stopped = "case " + " ".join("when instr(coalesce(error, ''), ?) > 0 then ?" for _ in STOPPED) + " else '' end"
    for jid, status, claimed, started, finished, off, why in e.execute(
            "select job_id, status, claimed_at, started_at, finished_at, " + off_sql("error") + ", " + stopped +
            " from executions where claimed_at >= ?", OFF + tuple(x for w, m in STOPPED for x in (m, w)) + (day,)):
        t = at(started) or at(claimed)
        if t >= SINCE:
            out["executions"].append([str(jid), str(status), t, at(finished), int(off or 0), str(why or "")])
try:
    data = json.load(open(os.path.join(H, "cron", "jobs.json")))
    jobs = data.get("jobs", data) if isinstance(data, dict) else data
    for j in (jobs.values() if isinstance(jobs, dict) else jobs):
        f = j.get("last_failure") or {}
        out["jobs"][str(j.get("id"))] = {"name": str(j.get("name") or ""), "no_agent": bool(j.get("no_agent")),
            "last_status": str(j.get("last_status") or ""), "failed_at": str(f.get("at") or ""),
            "failed_off": reason(f.get("detail")) == "off", "failed_why": reason(f.get("detail"))}
except Exception:
    pass
try: out["waiting"] = sorted(json.load(open(os.path.join(H, "waitlist.json"))))
except Exception: pass
try: out["rerun"] = [l.strip() for l in open(os.path.join(H, ".rerun_after_outage")) if l.strip()]
except Exception: pass
print(json.dumps(out))
'''.replace("__STOPPED__", repr(STOPPED)).replace("__MARKS__", repr(dict(_rules.MARKS))).replace("__TIMEOUT__", repr(_rules.TIMEOUT)).replace("__NOT_TIMEOUT__", repr(_rules.NOT_TIMEOUT))



#: Why a run failed for want of the model, by the reader's number (0: it did not): ``why`` in a run.
OFF_WHY = {1: "ai_off", 2: "ai_testing", 3: "ai_busy"}
WAITS = tuple(OFF_WHY.values())       # a run that failed this way and is parked shows as queued


def parse(out: str) -> Optional[dict]:
    try:
        d = json.loads(out)
    except (TypeError, ValueError):
        return None
    if not isinstance(d, dict):
        return None
    for k, empty in (("sessions", {}), ("messages", {}), ("executions", []), ("jobs", {}), ("waiting", []), ("rerun", [])):
        if not isinstance(d.get(k), type(empty)):
            d[k] = empty
    return d


# ── which kind of run a hermes session is ─────────────────────────────────────

def session_kind(sid: str, source: str, web_prefix: str = "web-") -> str:
    """``chat`` | ``noticeboard`` | ``voice`` | ``voice_check`` | ``job`` | ``other``."""
    if source == "cron" or sid.startswith("cron_"):
        return "job"
    if sid.startswith("voice-probe-"):
        return "voice_check"
    if sid.startswith("voice-"):
        return "voice"
    if sid.startswith(web_prefix):
        return "noticeboard" if "-noticeboard-" in sid else "chat"
    if source in ("matrix", "telegram"):
        return "chat"
    return "other"


def cron_job_of(sid: str) -> str:
    """``cron_<job id>_<YYYYmmdd>_<HHMMSS>`` -> the job id ("" for anything else)."""
    if not sid.startswith("cron_"):
        return ""
    parts = sid[len("cron_"):].rsplit("_", 2)
    return parts[0] if len(parts) == 3 else ""


def turns(messages: List[list], now: float) -> List[dict]:
    """One session's messages (``[role, ts, has_text, tool_calls, finish, off, tool_words]``, oldest first) -> its runs.

    A run starts with the person's message (several in a row are one run: a photo and its words) and takes in the
    agent's work until the next one. Outcome: ``done`` when it ended with words; ``failed`` (``off``: the AI computer
    was off) or ``working`` (the newest, still going) when not."""
    runs: List[dict] = []
    cur: Optional[dict] = None
    for role, ts, has_text, calls, finish, off, *rest in messages:
        words = rest[0] if rest and isinstance(rest[0], list) else []
        if role == "user":
            if cur is not None and not cur["answered"] and ts - cur["end"] <= SAME_REQUEST_SECONDS:
                cur["end"] = ts
                cur["off"] = cur["off"] or int(off or 0)
                continue                                  # still the same request
            cur = {"start": ts, "end": ts, "tools": 0, "used": [], "answered": False, "replied": False, "off": int(off or 0), "finish": ""}
            runs.append(cur)
            continue
        if cur is None:                                   # the agent spoke first (a reminder delivered later): its own run
            cur = {"start": ts, "end": ts, "tools": 0, "used": [], "answered": False, "replied": False, "off": 0, "finish": ""}
            runs.append(cur)
        cur["end"] = max(cur["end"], ts)
        cur["off"] = cur["off"] or int(off or 0)
        if role == "assistant":
            cur["answered"] = True
            cur["tools"] += int(calls or 0)
            for w in words:
                if isinstance(w, str) and w not in cur["used"]:
                    cur["used"].append(w)
            cur["finish"] = finish or cur["finish"]
            if has_text and not calls:
                cur["replied"] = True
    for i, r in enumerate(runs):
        last = i == len(runs) - 1
        if r["off"]:
            r["outcome"], r["why"] = "failed", OFF_WHY.get(int(r["off"]), "ai_off")
        elif r["replied"]:
            r["outcome"], r["why"] = "done", ""
        elif last and now - r["end"] < WORKING_SECONDS:
            r["outcome"], r["why"] = "working", ""
        else:
            r["outcome"], r["why"] = "failed", "no_reply"
    return runs


def _due_rerun() -> Optional[Callable]:
    """infra/agent-jobs/rerun_after_outage.due: which failed jobs will run again when the AI computer is back."""
    path = Path(__file__).resolve().parents[1] / "infra" / "agent-jobs" / "rerun_after_outage.py"
    try:
        spec = importlib.util.spec_from_file_location("logos_rerun_after_outage", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod.due
    except Exception:
        return None


_due = _due_rerun()


# A mark for each reason, as the rerun script finds it (the reader sends the reason, never the failure's text).
_MARK_OF = {"off": "model_server_off", "testing": "model_busy_testing", "busy": "model_busy_line", "timeout": "timed out"}


def _queued_jobs(jobs: Mapping[str, Mapping[str, Any]], rerun: List[str], now: float) -> set:
    """Ids of the jobs whose last failure (the AI computer off) will be run again when it is back."""
    if _due is None:
        return set()
    import datetime as dt
    shaped = [{"id": jid, "name": j.get("name"), "no_agent": j.get("no_agent"), "last_status": j.get("last_status"),
               "last_failure": {"at": j.get("failed_at"),
                                "detail": _MARK_OF.get(j.get("failed_why") or ("off" if j.get("failed_off") else ""), "")}}
              for jid, j in jobs.items() if j.get("failed_at")]
    try:
        return {jid for jid, _key in _due(shaped, dt.datetime.fromtimestamp(now).astimezone(), set(rerun))}
    except Exception:
        return set()


STOPPED_WHY = tuple(why for why, _words in STOPPED)
EXEC_OUTCOME = {"completed": "done", "failed": "failed", "unknown": "failed", "cancelled": "stopped", "missed": "missed",
                "claimed": "working", "running": "working"}


def build(raw: Mapping[str, Any], now: float, stops: Optional[List[float]] = None, web_prefix: str = "web-") -> Dict[str, Any]:
    """The agent's runs, newest first, each ``{start, end, kind, job, sid, source, who, outcome, why, tools}``, and
    per day the quick checks that did not need the model (``{"YYYY-MM-DD": n}``). ``stops``: when someone pressed
    Stop on a reply of this agent in the app (gateway/activity.py)."""
    sessions: Mapping[str, Mapping[str, Any]] = raw.get("sessions") or {}
    jobs: Mapping[str, Mapping[str, Any]] = raw.get("jobs") or {}
    waiting = set(raw.get("waiting") or [])
    runs: List[dict] = []
    cron_runs: Dict[str, List[dict]] = {}
    for sid, msgs in (raw.get("messages") or {}).items():
        s = sessions.get(sid) or {}
        kind = session_kind(sid, str(s.get("source") or ""), web_prefix)
        found = turns(msgs, now)
        for i, r in enumerate(found):
            r.update(sid=sid, source=str(s.get("source") or ""), who=str(s.get("who") or ""), kind=kind, job="")
            if kind == "job":
                r["job"] = cron_job_of(sid)
                cron_runs.setdefault(r["job"], []).append(r)
                continue                                  # placed with its scheduled run below
            if r["outcome"] == "failed" and (r["why"] in WAITS or r["why"] == "no_reply") and i == len(found) - 1 and sid in waiting:
                r["outcome"] = "queued"
            if kind in ("chat", "noticeboard", "other") and r["outcome"] in ("failed", "working") and any(
                    r["start"] - 5 <= t <= max(r["end"], r["start"]) + 120 for t in stops or []):
                r["outcome"], r["why"] = "stopped", ""
            runs.append(r)
    queued = _queued_jobs(jobs, list(raw.get("rerun") or []), now)
    checks: Dict[str, int] = {}
    latest_failed: Dict[str, dict] = {}
    for jid, status, started, finished, off, *more in sorted(raw.get("executions") or [], key=lambda e: e[2]):
        job = jobs.get(jid) or {}
        outcome = EXEC_OUTCOME.get(status, "failed")
        stopped = more[0] if more and more[0] in STOPPED_WHY else ""
        session = None
        for r in cron_runs.get(jid, []):
            if not r.get("_used") and abs(r["start"] - started) <= MATCH_SECONDS:
                session, r["_used"] = r, True
                break
        if session is None and outcome == "done":
            day = time.strftime("%Y-%m-%d", time.localtime(started))
            checks[day] = checks.get(day, 0) + 1          # a quick check, or a script: nothing worth a row
            continue
        run = {"start": started, "end": finished or (session or {}).get("end") or started, "kind": "job", "job": jid,
               "sid": (session or {}).get("sid", ""), "source": "cron", "who": "", "tools": (session or {}).get("tools", 0),
               "used": list((session or {}).get("used") or []),
               "outcome": outcome,
               "why": (OFF_WHY.get(int(off or 0)) or ((session or {}).get("why") if (session or {}).get("why") in WAITS else "")
                       or stopped) if outcome == "failed" else "",
               "no_model": bool(job.get("no_agent"))}
        if outcome == "failed":
            latest_failed[jid] = run
        runs.append(run)
    for r in [r for rs in cron_runs.values() for r in rs if not r.pop("_used", False)]:
        r["no_model"] = False
        runs.append(r)                                    # a scheduled session with no run on record (older hermes)
    for jid, run in latest_failed.items():
        if jid in queued:                 # off, being tested, busy, or it gave up waiting: it runs again by itself
            run["outcome"] = "queued"
    for r in runs:
        r.pop("_used", None)
        if r["kind"] == "job" and jobs.get(r["job"], {}).get("name") in NOTICEBOARD_JOBS:
            r["kind"] = "noticeboard"
    runs.sort(key=lambda r: r["start"], reverse=True)
    return {"runs": runs, "checks": checks}


# ── what one person sees ──────────────────────────────────────────────────────

KIND_WORDS = {"chat": "Chat reply", "noticeboard": "Noticeboard", "voice": "House speaker", "voice_check": "Speaker check",
              "other": "Asked by Logos", "job": "Scheduled job"}
LOGOS_CHAT = "Chat message"          # one Logos answered itself: there was no reply by the agent


def view(built: Mapping[str, Any], *, agent: str, jobs: Mapping[str, Mapping[str, Any]], may_use: bool,
         visible: Callable[[Mapping[str, Any]], Optional[str]], chat_id: Callable[[str], Optional[str]],
         admin: bool, job_label: Callable[[str], str], managed: Callable[[str], bool],
         own_agent: bool = False) -> Dict[str, Any]:
    """The runs one person may see, each ``{start, seconds, kind, label, outcome, why, tools, open}``: never content.

    - Someone the agent belongs to sees its scheduled jobs, speaker and Logos runs, and the conversations the
      Chat screen would show them (:func:`gateway.dashboard_api.visible_conversation`); on a shared agent, only
      their own.
    - The household admin sees every run of every agent, still only times, kinds and outcomes; a routine someone
      asked their agent for is not named to them unless the agent is theirs too (its name may say what it is for).
    - ``open``: where the run can be opened (its chat), only for a conversation the person may read.
    - ``used``: the tools in words, in order of first use (30 Nov), only on the person's own runs: every run of
      an agent that is theirs alone (``own_agent``); on a shared agent, only their own conversations. Otherwise None,
      the admin's view of someone else's agent included: they see the count alone.
    - A request's record (6 Dec; ``handled``, ``detail``, ``steps``: who handled it, in one line, and its stages)
      goes with its row to whoever may see the row: it holds fixed words only. A spoken request is a speaker run,
      seen as speaker runs are. A chat message Logos answered itself is a conversation, and Logos keeps no name
      with it: so it is shown on an agent that is the person's alone (every chat there is theirs) and to the
      admin, and on a shared agent to nobody else.
    """
    out: List[dict] = []
    for r in built.get("runs") or []:
        scheduled = r.get("source") == "cron"
        conversation = r["kind"] == "chat" or (r["kind"] == "noticeboard" and not scheduled)
        where = visible({"id": r.get("sid", ""), "source": r.get("source", ""),
                         "user_id": f"@{r['who']}:x" if r.get("who") else ""}) if may_use and r.get("sid") else None
        by_logos = r.get("source") == LOGOS_SOURCE
        if by_logos and conversation:
            where = "matrix" if own_agent else None
        if not admin and not (may_use and (where is not None or not conversation)):
            continue
        if scheduled:
            name = (jobs.get(r.get("job", "")) or {}).get("name") or ""
            label = job_label(name) if name and (managed(name) or may_use) else "A routine someone asked for"
        else:
            label = LOGOS_CHAT if by_logos and conversation else KIND_WORDS.get(r["kind"], "Run")
        link = None
        if where == "web":
            cid = chat_id(r["sid"])
            link = f"#/chat/{agent}/{cid}" if cid else None
        elif where in ("matrix", "telegram"):
            link = f"#/chat/{agent}"
        names = may_use and (own_agent or (conversation and where in ("web", "matrix", "telegram")))
        end = r.get("end") or r["start"]
        took = max(0.0, end - r["start"])
        request = r.get("request") if isinstance(r.get("request"), Mapping) else None
        out.append({"start": int(r["start"]),
                    # What Logos does itself takes well under a second: said to a tenth, not as "0 s".
                    "seconds": (round(took, 1) if by_logos and took < 10 else int(round(took))) if r["outcome"] != "working" else None,
                    "kind": r["kind"] if r["kind"] != "voice_check" else "voice", "label": label, "outcome": r["outcome"],
                    "why": r.get("why") or "", "tools": int(r.get("tools") or 0), "open": link,
                    "used": [str(w) for w in r.get("used") or []] if names else None,
                    **({"handled": str(request.get("handled") or ""), "detail": str(request.get("detail") or ""),
                        "steps": [str(s) for s in request.get("steps") or []]} if request else {})})
    return {"runs": out, "checks": dict(built.get("checks") or {})}


# ── reading, with a short cache ───────────────────────────────────────────────

_cache: Dict[tuple, tuple] = {}


def since_for(days: int, now: float) -> float:
    """Midnight (server time) ``days - 1`` days ago: ``days=1`` is today."""
    t = time.localtime(now)
    midnight = time.mktime((t.tm_year, t.tm_mon, t.tm_mday, 0, 0, 0, 0, 0, -1))
    return midnight - (max(1, min(READ_MAX_DAYS, days)) - 1) * 86400


def read(runtime: Any, agent: str, days: int, now: float = 0.0) -> Optional[dict]:
    """The reader's answer for this agent, or None (no volume, or it failed). Blocks: run it in a thread."""
    from gateway import agent_stats
    now = now or time.time()
    days = max(1, min(READ_MAX_DAYS, int(days)))
    key = (agent, days)
    hit = _cache.get(key)
    if hit and now - hit[0] < CACHE_SECONDS:
        return hit[1]
    try:
        out = agent_stats._run(runtime, f"logos-home-{agent}", "/opt/data", "/usr/local/bin/python3", agent_stats.AGENT_IMAGE,
                               ["-c", READER, str(since_for(days, now)), json.dumps([TOOL_WORDS, TOOL_PREFIXES, OTHER_TOOL])])
        value = parse(out) if out is not None else None
    except Exception:
        value = None
    if value is not None:
        _cache[key] = (now, value)
    return value
