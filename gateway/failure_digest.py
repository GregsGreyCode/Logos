"""What failed and why (7 Dec): for a day, or the last 7 days, what was not done or not answered, grouped by its
fixed reason and counted, against the period before. Arithmetic over what Logos already keeps: no model call, no
new record, and never what was said.

The owner wants Logos to get better from evidence, not opinion. This is the evidence, readable by itself: "House
speaker: 6 requests not answered because the AI computer was busy with a game", "House speaker: 4 quick commands
went to the agent because nothing matched", "Routines: 2 scene steps were not done". What it is for later (agents
proposing a change to a rule from it, a test suite judging the change, the owner approving) is **not built**
(docs/failure-digest.md).

**What it counts**, each from a record that already exists and holds fixed words and numbers only:

- **The house speaker**: each request's record (gateway/request_record.py: its outcome and fixed reason, and
  whether Logos's quick commands nearly matched). 14 days are kept, which is this period and the one before.
- **Chat replies, scheduled jobs, noticeboard checks**: the runs the Activity page shows (gateway/run_timeline.py,
  kept by gateway/activity_history.py): failed, missed, or left waiting for the model. A chat message is
  counted here and not from its request record, so one that waited is not counted twice.
- **Routines**: the steps of a run that were not done (gateway/routines.py ``routine-runs.json``), by the kind of
  step. Never a step's own reason: that line can name a scene or a light.
- **The homelab gate**: what it refused, what did not work, what nobody answered (gateway/homelab_gate.py's log),
  for whoever approves homelab actions.
- Beside the lines, not in the count: how long the AI computer was off (gateway/activity_history.py), and how
  many speaker requests sounded misheard this calendar week (gateway/voice_learn.py).

**A line** is one reason in one place: where (``speaker``, ``chat``, ``job``, ``noticeboard``, ``other``,
``routine``, ``homelab``), which layer it belongs to (``logos``: the fixed code and its checks; ``agent``: the
agent, or the model it thinks with), how many, how many in the period before, and per agent. ``kind`` says how to
read it: ``problem`` (not done or not answered), or ``by_design`` (not answered on purpose: a permission, the wake
word, something private), which is listed apart and never in the total. A rule that fires far more often than it
should is evidence too.

**Periods** (:func:`window`): ``yesterday`` against the day before; ``today`` so far against the whole of
yesterday (as the Activity page's tiles do); ``week``, today and the six days before, against the seven before
that. Computed when asked, not kept: a finished day's numbers no longer change, so a nightly job would write down
what one pass over a fortnight of rows gives anyway, and could itself fail.

**Who sees what** is decided by the caller, before anything is counted: :func:`digest` is given only the rows this
person may see (gateway/dashboard_api.py ``handle_failure_digest``: the rules the Activity page has), or an
agent's own (gateway/fast_home_api.py, its ``recent_requests`` tool).
"""
from __future__ import annotations

import time
from typing import Any, Dict, Iterable, List, Mapping, NamedTuple, Optional, Tuple

PERIODS = ("yesterday", "today", "week")
PERIOD_WORDS = {"yesterday": "Yesterday", "today": "Today so far", "week": "The last 7 days"}
BEFORE_WORDS = {"yesterday": "the day before", "today": "yesterday", "week": "the 7 days before"}
#: The Activity page's own range (gateway/ui/activity.js) that holds a period's rows.
RANGE = {"yesterday": 7, "today": 1, "week": 7}

WHERE_WORDS = {"speaker": "House speaker", "chat": "Chat", "job": "Scheduled jobs", "noticeboard": "Noticeboard checks",
               "other": "Asked by Logos", "routine": "Routines", "homelab": "Homelab"}
LAYER_WORDS = {"logos": "Logos", "agent": "The agent"}
KINDS = ("problem", "by_design")


class Line(NamedTuple):
    where: str
    layer: str
    kind: str
    one: str                    # the words for a count of one
    many: str                   # … and of ``{n}``
    link: str = ""              # the Activity page's filter that shows the rows behind it ("" when it has none)


def _s(words: str) -> Tuple[str, str]:
    """``"{n} request{s} not answered"`` -> the words for one, and for many."""
    return words.replace("{n}", "1").replace("{s}", ""), words.replace("{s}", "s")


LINES: Dict[str, Line] = {}


def _add(key: str, where: str, layer: str, kind: str, words: Any, link: str = "") -> None:
    one, many = _s(words) if isinstance(words, str) else words
    LINES[key] = Line(where, layer, kind, one, many, link)


# The house speaker: a request's outcome and reason (request_record.OUTCOMES, REASONS).
for _why, _words in (("model_off_game", "the AI computer was busy with a game"), ("model_off", "the AI computer was off"),
                     ("model_testing", "the model was being tested"),
                     ("agent_down", "the agent could not be reached"),
                     ("agent_failed", "something went wrong while the agent worked on it"),
                     ("not_backed", "the agent said something was done that it had not done"),
                     ("not_done", "the agent did nothing for a command, even when asked once more")):
    _add(f"speaker.not_answered.{_why}", "speaker", "agent", "problem",
         "{n} request{s} not answered because " + _words, f"kind=voice&why={_why}")
# 7 Dec: the agent said a timer was set (or what was left on one) and no timer tool ran. Logos did it itself, or said
# it was not set: counted either way, as the agent's ("said it did something it did not").
_add("speaker.claimed_no_tool", "speaker", "agent", "problem",
     ("1 time the agent said it set or checked a timer without doing it",
      "{n} times the agent said it set or checked a timer without doing it"), "kind=voice&why=claimed_no_tool")
_add("chat.claimed_no_tool", "chat", "agent", "problem",
     ("1 time the agent said it set or checked a timer without doing it",
      "{n} times the agent said it set or checked a timer without doing it"), "kind=chat&why=claimed_no_tool")
_add("speaker.not_answered.unknown", "speaker", "agent", "problem", "{n} request{s} not answered, with no reason kept",
     "kind=voice&outcome=failed")
_add("speaker.slow", "speaker", "agent", "problem",
     ("1 answer took too long to say aloud and went to the chat", "{n} answers took too long to say aloud and went to the chat"))
_add("speaker.sounded", "speaker", "logos", "problem",
     ("1 quick command went to the agent because nothing matched", "{n} quick commands went to the agent because nothing matched"))
_add("speaker.private", "speaker", "logos", "by_design",
     ("1 answer was private, so it went to the chat and was not said aloud",
      "{n} answers were private, so they went to the chat and were not said aloud"))
_add("speaker.refused.permission_off", "speaker", "logos", "by_design",
     "{n} request{s} refused because answering at the speaker is turned off in Permissions", "kind=voice&why=permission_off")
_add("speaker.refused.voice_not_allowed", "speaker", "logos", "by_design",
     "{n} request{s} refused because the agent answers only its own people at the speaker", "kind=voice&why=voice_not_allowed")
_add("speaker.no_wake_word", "speaker", "logos", "by_design",
     ("1 time something was heard without the wake word, and nothing answered",
      "{n} times something was heard without the wake word, and nothing answered"), "kind=voice&why=no_wake_word")
_add("speaker.not_for_me", "speaker", "agent", "by_design",
     "{n} request{s} the agent took as not meant for it", "kind=voice&outcome=skipped")
# 7 Dec: the speaker woke at once on a "maybe" and the wake word's second check then found no name: nothing answered.
_add("speaker.not_the_name", "speaker", "logos", "by_design",
     ("1 time the speaker woke on a near-miss of a name, and nothing answered",
      "{n} times the speaker woke on a near-miss of a name, and nothing answered"), "kind=voice&why=not_the_name")
# 7 Dec, speaker tests (gateway/speaker_tests.py): speech heard after the name and no words made of it; a filler
# word on its own, or nothing at all, after the name.
_add("speaker.unclear", "speaker", "logos", "problem",
     ("1 time speech was heard after the name and no words were made of it",
      "{n} times speech was heard after the name and no words were made of it"), "kind=voice&why=unclear")
_add("speaker.filler", "speaker", "logos", "by_design",
     ("1 time only a filler word was said after the name, and nothing answered",
      "{n} times only a filler word was said after the name, and nothing answered"), "kind=voice&why=filler")
_add("speaker.too_long", "speaker", "logos", "by_design",
     ("1 time speech was too long to be a request for the speaker, and nothing answered",
      "{n} times speech was too long to be a request for the speaker, and nothing answered"), "kind=voice&why=too_long")
_add("speaker.nothing_said", "speaker", "logos", "by_design",
     ("1 time nothing was said after the name", "{n} times nothing was said after the name"),
     "kind=voice&why=nothing_said")
# 7 Dec: the agent said the house had no such light, device or room without checking with a tool; asked once more.
_add("speaker.denied_no_tool", "speaker", "agent", "problem",
     ("1 time the agent said something in the house did not exist without checking, and was asked again",
      "{n} times the agent said something in the house did not exist without checking, and was asked again"),
     "kind=voice&why=denied_no_tool")
# 7 Dec, speaker test firm_second_try (gateway/misheard.py): a command the agent did nothing for, asked once more firmly.
_add("speaker.second_try", "speaker", "agent", "problem",
     ("1 time the agent did nothing for a command and was asked once more",
      "{n} times the agent did nothing for a command and was asked once more"))

# Chat replies, scheduled jobs, noticeboard checks, what Logos asked the agent: the Activity page's runs.
for _kind, (_one, _many) in {"chat": ("reply", "replies"), "job": ("job", "jobs"), "noticeboard": ("check", "checks"),
                             "other": ("request", "requests")}.items():
    _add(f"{_kind}.failed.ai_off", _kind, "agent", "problem",
         (f"1 {_one} failed because the AI computer was off", f"{{n}} {_many} failed because the AI computer was off"),
         f"kind={_kind}&outcome=failed&why=ai_off")
    _add(f"{_kind}.failed.ai_testing", _kind, "agent", "problem",
         (f"1 {_one} failed because the model was being tested", f"{{n}} {_many} failed because the model was being tested"),
         f"kind={_kind}&outcome=failed&why=ai_testing")
    _add(f"{_kind}.failed.ai_busy", _kind, "agent", "problem",
         (f"1 {_one} failed because the model was busy", f"{{n}} {_many} failed because the model was busy"),
         f"kind={_kind}&outcome=failed&why=ai_busy")
    _add(f"{_kind}.failed.no_reply", _kind, "agent", "problem",
         (f"1 {_one} never came: the agent stopped without an answer", f"{{n}} {_many} never came: the agent stopped without an answer"),
         f"kind={_kind}&outcome=failed&why=no_reply")
    _add(f"{_kind}.failed.unknown", _kind, "agent", "problem",
         (f"1 {_one} failed, with no reason kept", f"{{n}} {_many} failed, with no reason kept"), f"kind={_kind}&outcome=failed")
    _add(f"{_kind}.queued", _kind, "agent", "problem",
         (f"1 {_one} left waiting for the model", f"{{n}} {_many} left waiting for the model"),
         f"kind={_kind}&outcome=queued")
    _add(f"{_kind}.missed", _kind, "agent", "problem",
         (f"1 {_one} did not run at its time", f"{{n}} {_many} did not run at their time"), f"kind={_kind}&outcome=missed")
# 7 Dec: a scheduled job (or noticeboard check) Logos stopped (infra/agent-plugins/logos-job-limits): it asked for the
# same step again and again, or used all its steps. Recorded as failed; nothing of it went to the chat.
for _kind, _one, _many in (("job", "job", "jobs"), ("noticeboard", "check", "checks")):
    _add(f"{_kind}.failed.loop", _kind, "agent", "problem",
         (f"1 {_one} went round in circles and was stopped", f"{{n}} {_many} went round in circles and were stopped"),
         f"kind={_kind}&outcome=failed&why=loop")
    _add(f"{_kind}.failed.cap", _kind, "agent", "problem",
         (f"1 {_one} ran out of steps before it finished", f"{{n}} {_many} ran out of steps before they finished"),
         f"kind={_kind}&outcome=failed&why=cap")

# Routines: a step that was not done, by its kind (routines.STEPS) and who does it (routines.step_by).
STEP_WORDS = {"timer": "timer", "say": "say-a-line", "scene": "scene", "lights": "lights", "list_add": "list",
              "wait": "wait", "ask_agent": "ask-the-agent", "other": "other"}
for _kind, _word in STEP_WORDS.items():
    _add(f"routine.{_kind}", "routine", "agent" if _kind == "ask_agent" else "logos", "problem",
         (f"1 {_word} step was not done", f"{{n}} {_word} steps were not done"))

# The homelab gate's log (homelab_gate.EVENT_WORDS): the gate is Logos's own check.
_add("homelab.failed", "homelab", "logos", "problem", ("1 approved action did not work", "{n} approved actions did not work"))
_add("homelab.expired", "homelab", "logos", "problem",
     ("1 request was not answered by an approver in a day", "{n} requests were not answered by an approver in a day"))
_add("homelab.denied", "homelab", "logos", "by_design", "{n} request{s} denied by an approver")
_add("homelab.refused_unknown", "homelab", "logos", "by_design", "{n} request{s} refused: not on the menu")
_add("homelab.refused_read_only", "homelab", "logos", "by_design", "{n} request{s} refused: the agent may only read")
_add("homelab.refused_limit", "homelab", "logos", "by_design", "{n} request{s} refused: too many tries")
_add("homelab.refused_not_approver", "homelab", "logos", "by_design",
     ("1 answer refused: it came from someone who is not an approver", "{n} answers refused: they came from someone who is not an approver"))


# ── the periods ───────────────────────────────────────────────────────────────────────────────

def midnight(now: float) -> float:
    t = time.localtime(now)
    return time.mktime((t.tm_year, t.tm_mon, t.tm_mday, 0, 0, 0, 0, 0, -1))


def window(period: str, now: float) -> Tuple[float, float, float]:
    """``(before, since, until)``: the period is ``since`` up to ``until``, the one before it ``before`` up to
    ``since`` (server time, as the Activity page's days are: run_timeline.since_for)."""
    m = midnight(now)
    if period == "yesterday":
        return m - 2 * 86400, m - 86400, m
    if period == "today":
        return m - 86400, m, now
    return m - 13 * 86400, m - 6 * 86400, now


def first_day(period: str, now: float) -> str:
    """The first day (``YYYY-MM-DD``) either period touches."""
    return time.strftime("%Y-%m-%d", time.localtime(window(period, now)[0] + 3600))


# ── what each source says went wrong: (key, agent, when, a name for the thing itself) ─────────────────

Item = Tuple[str, str, float, str]
_NOT_ANSWERED = ("model_off_game", "model_off", "model_testing", "agent_down", "agent_failed", "not_backed", "not_done")
_REFUSED = ("permission_off", "voice_not_allowed")
_RUN_KINDS = ("chat", "job", "noticeboard", "other")


def from_records(records: Iterable[Mapping[str, Any]]) -> List[Item]:
    """The house speaker's requests. One can be on two lines: the quick commands nearly matched (Logos's miss), and
    then the AI computer was off (why it was not answered). Chat messages are counted from their runs."""
    out: List[Item] = []
    for r in records:
        agent, at, rid = str(r.get("agent") or ""), float(r.get("at") or 0), "request:" + str(r.get("id") or "")
        outcome, why = r.get("outcome"), r.get("reason")
        claimed = why == "claimed_no_tool" and r.get("where") in ("speaker", "chat")
        if claimed:
            out.append((f"{r['where']}.claimed_no_tool", agent, at, rid))     # a timer claimed, no tool (7 Dec)
        if r.get("where") != "speaker":
            continue
        key = ""
        if claimed:
            pass
        elif outcome == "not_answered":
            key = f"speaker.not_answered.{why if why in _NOT_ANSWERED else 'unknown'}"
        elif outcome == "in_chat":
            key = {"took_too_long": "speaker.slow", "private": "speaker.private"}.get(why, "")
        elif outcome == "refused":
            key = f"speaker.refused.{why if why in _REFUSED else 'voice_not_allowed'}"
        elif outcome == "not_for_me":
            key = {"no_wake_word": "speaker.no_wake_word", "not_the_name": "speaker.not_the_name",
                   "filler": "speaker.filler", "nothing_said": "speaker.nothing_said", "too_long": "speaker.too_long"}.get(why, "speaker.not_for_me")
        elif outcome == "unclear":
            key = "speaker.unclear"
        if key:
            out.append((key, agent, at, rid))
        if why in ("denied_no_tool", "denied_no_family_tool"):
            out.append(("speaker.denied_no_tool", agent, at, rid))     # asked once more, however it then ended
        if any(s.get("stage") == "agent" and s.get("second_try") for s in r.get("path") or []):
            out.append(("speaker.second_try", agent, at, rid))         # 7 Dec: asked once more firmly, however it ended
        if any(s.get("stage") == "logos" and s.get("outcome") == "no_match" and s.get("reason") == "sounded_like_one"
               for s in r.get("path") or []):
            out.append(("speaker.sounded", agent, at, rid))
    return out


def from_runs(agent: str, runs: Iterable[Mapping[str, Any]]) -> List[Item]:
    """An agent's runs, as the Activity page has them (``start``, ``kind``, ``outcome``, ``why``). Not the house
    speaker's (its requests' records say more), and not a row that came from a request's record."""
    out: List[Item] = []
    for r in runs:
        kind, outcome = r.get("kind"), r.get("outcome")
        if kind not in _RUN_KINDS or r.get("handled") or r.get("source") == "logos":
            continue
        start = float(r.get("start") or 0)
        key = ""
        if outcome == "failed":
            why = r.get("why")
            key = f"{kind}.failed.{why}" if f"{kind}.failed.{why}" in LINES else f"{kind}.failed.unknown"
        elif outcome in ("queued", "missed"):
            key = f"{kind}.{outcome}"
        if key:
            out.append((key, agent, start, f"run:{agent}:{kind}:{start}"))
    return out


def from_routines(agent: str, runs: Iterable[Mapping[str, Any]]) -> List[Item]:
    """The steps of an agent's routine runs that were not done (``failed``, or ``skipped``: could not be done)."""
    out: List[Item] = []
    for run in runs:
        for i, step in enumerate(run.get("steps") or []):
            if step.get("outcome") in ("failed", "skipped"):
                kind = step.get("kind") if step.get("kind") in STEP_WORDS else "other"
                out.append((f"routine.{kind}", agent, float(run.get("at") or 0), f"step:{agent}:{run.get('id')}:{i}"))
    return out


def from_homelab(log: Iterable[Mapping[str, Any]]) -> List[Item]:
    """The homelab gate's log lines that are a refusal, a failure, or a question nobody answered."""
    out: List[Item] = []
    for n, line in enumerate(log):
        key = f"homelab.{line.get('event')}"
        if key in LINES:
            ts = float(line.get("ts") or 0)
            out.append((key, str(line.get("agent") or ""), ts, f"homelab:{ts}:{n}"))
    return out


# ── in words ────────────────────────────────────────────────────────────────────────────────

def _span(minutes: float) -> str:
    m = int(round(minutes))
    return f"{m} min" if m < 60 else f"{m // 60} h" + (f" {m % 60} min" if m % 60 else "")


def trend_words(now: float, before: Optional[float], period: str, fmt: Any = lambda n: f"{int(n):,}") -> str:
    """"2 more than the day before", "the same as yesterday", "none the 7 days before"; "" when the period before
    is not known."""
    if before is None:
        return ""
    then = BEFORE_WORDS[period]
    if not before:
        return f"none {then}" if now else ""
    if now == before:
        return f"the same as {then}"
    return f"{fmt(abs(now - before))} {'more' if now > before else 'fewer'} than {then}"


def sentence(key: str, n: int) -> str:
    """"House speaker: 6 requests not answered because the AI computer was busy with a game"."""
    line = LINES[key]
    return f"{WHERE_WORDS[line.where]}: " + (line.one if n == 1 else line.many.replace("{n}", f"{n:,}"))


def digest(*, period: str, now: float, agents: Mapping[str, str], items: Iterable[Item], seen: Optional[Mapping[str, int]] = None,
           known_from: Optional[Mapping[str, float]] = None, model_days: Optional[Mapping[str, Mapping[str, Any]]] = None,
           misheard: Optional[Mapping[str, Mapping[str, Any]]] = None, unread: Iterable[str] = (), links: bool = True) -> Dict[str, Any]:
    """The digest of one period.

    ``agents``: name -> display name, the ones counted (an item of any other agent is left out). ``items``: what
    went wrong (:func:`from_records` and the others), from at least :func:`window`'s ``before`` on. ``seen``: how
    many requests there were in all in the period, by where (for "of 40"). ``known_from``: by where, the time of
    the oldest evidence there is; a line whose evidence starts after the first half of the period before has no
    trend (a record that did not exist yet is not "none"). ``model_days``: activity_history's per-day numbers.
    ``misheard``: voice_learn.weeks(). ``unread``: display names of agents whose runs could not be read.
    ``links``: with where each line's rows can be opened (the dashboard; not for the agent's tool)."""
    if period not in PERIODS:
        period = "yesterday"
    before, since, until = window(period, now)
    counts: Dict[str, Dict[str, Dict[str, int]]] = {}                 # key -> "now" | "before" -> agent -> n
    things = {"now": set(), "before": set()}                          # the distinct things with a problem
    for key, agent, at, thing in items:
        if key not in LINES or agent not in agents or not before <= at < until:
            continue
        when = "now" if at >= since else "before"
        by = counts.setdefault(key, {"now": {}, "before": {}})[when]
        by[agent] = by.get(agent, 0) + 1
        if LINES[key].kind == "problem":
            things[when].add(thing)
    known_from = known_from or {}

    def known(where: str) -> bool:
        return where not in known_from or known_from[where] <= before + (since - before) / 2

    out: Dict[str, List[Dict[str, Any]]] = {"problem": [], "by_design": [], "gone": []}
    for key, c in counts.items():
        line = LINES[key]
        n, then = sum(c["now"].values()), sum(c["before"].values()) if known(line.where) else None
        row: Dict[str, Any] = {"key": key, "where": line.where, "layer": line.layer, "kind": line.kind, "count": n,
                               "before": then, "text": sentence(key, n or then or 0), "trend": trend_words(n, then, period),
                               "agents": [{"agent": a, "name": agents[a], "count": k,
                                           **({"open": f"#/agents/{a}/activity?range={RANGE[period]}&{line.link}"}
                                              if links and line.link else {})}
                                          for a, k in sorted(c["now"].items(), key=lambda x: (-x[1], x[0]))]}
        if n:
            out[line.kind].append(row)
        elif then and line.kind == "problem":
            out["gone"].append({**row, "text": f"{sentence(key, then)} {BEFORE_WORDS[period]}, none {_this(period)}"})
    for rows in out.values():
        rows.sort(key=lambda r: (-(r["count"] or r["before"] or 0), r["key"]))
    total = len(things["now"])
    # The total's trend only when every place that has a line had evidence in the period before.
    total_before = len(things["before"]) if all(known(w) for w in WHERE_WORDS) else None
    seen = {k: int(v) for k, v in (seen or {}).items() if v}
    return {"period": period, "period_words": PERIOD_WORDS[period], "before_words": BEFORE_WORDS[period],
            "since": int(since), "until": int(until), "total": total, "total_before": total_before,
            "headline": headline(period, total, total_before, bool(seen or counts)), "seen": seen,
            "lines": out["problem"], "by_design": out["by_design"], "gone": out["gone"],
            "context": _context(period, now, model_days, misheard), "unread": sorted(unread)}


def _this(period: str) -> str:
    return {"yesterday": "yesterday", "today": "today", "week": "in the last 7 days"}[period]


def headline(period: str, total: int, before: Optional[int], any_evidence: bool) -> str:
    when = _this(period)
    if not total:
        return f"Nothing failed {when}." if any_evidence else f"Nothing failed {when}: nothing was asked, and nothing ran."
    words = f"{total:,} thing{'s were' if total != 1 else ' was'} not done or not answered {when}"
    trend = trend_words(total, before, period)
    return f"{words}: {trend}." if trend else f"{words}."


def _context(period: str, now: float, model_days: Optional[Mapping[str, Mapping[str, Any]]],
             misheard: Optional[Mapping[str, Mapping[str, Any]]]) -> List[Dict[str, Any]]:
    """Beside the lines: how long the AI computer was off, and (the week only) how many speaker requests sounded
    misheard this calendar week, which is how those are kept."""
    before, since, until = window(period, now)
    out: List[Dict[str, Any]] = []
    if model_days:
        day = lambda ts: time.strftime("%Y-%m-%d", time.localtime(ts))            # noqa: E731
        off = lambda a, b: sum(float((v or {}).get("off_min") or 0) for k, v in model_days.items()   # noqa: E731
                               if day(a + 3600) <= k <= day(b - 1))
        mins, then = off(since, until), off(before, since)
        if mins >= 1 or then >= 1:
            trend = trend_words(round(mins), round(then), period, _span)
            out.append({"key": "ai_off", "minutes": round(mins), "before": round(then),
                        "text": (f"The AI computer was off for {_span(mins)}" if mins >= 1 else "The AI computer was never off")
                                + (f": {trend}" if trend else "")})
    if misheard and period == "week":
        from gateway import voice_learn
        row = misheard.get(voice_learn.week(now)) or {}
        last = misheard.get(voice_learn.week(now - 7 * 86400)) or {}
        turns, wrong = int(row.get("turns") or 0), int(row.get("misheard") or 0)
        if turns:
            was = f" (last week: {int(last.get('misheard') or 0):,} of {int(last['turns']):,})" if last.get("turns") else ""
            out.append({"key": "misheard", "count": wrong, "of": turns,
                        "text": f"House speaker: {wrong:,} of {turns:,} requests since Monday sounded misheard "
                                f"(said again, undone, or the answer asked what was meant){was}"})
    return out


# ── for the agent: "what went wrong this week?" ───────────────────────────────────────────────

TELL = ("This is a count of what was not done or not answered for you, by reason, against the period before. It is "
        "arithmetic over fixed records: it holds no words, so say what went wrong and how often, never what was said. "
        "Say the lines as they are; do not guess at causes they do not give.")
TELL_TODAY = " Today's chat replies and scheduled jobs are not counted yet; the house speaker's requests and routines are."


def for_agent(d: Mapping[str, Any]) -> Dict[str, Any]:
    """A digest as the agent's ``recent_requests`` tool gives it: the lines in words, nothing to open."""
    say = lambda r: r["text"] + (f" ({r['trend']})" if r.get("trend") else "")     # noqa: E731
    return {"done": True, "period": d["period_words"], "summary": d["headline"],
            "not_done_or_not_answered": [say(r) for r in d["lines"]],
            "not_answered_on_purpose": [say(r) for r in d["by_design"]],
            "no_longer_happening": [r["text"] for r in d["gone"]],
            "also": [c["text"] for c in d["context"]],
            "tell": TELL + (TELL_TODAY if d["period"] != "yesterday" else "")}


async def agent_digest(app: Any, agent: str, name: str, period: str, now: Optional[float] = None) -> Dict[str, Any]:
    """One agent's own digest, for its tool (gateway/fast_home_api.py ``op: requests`` with a ``period``): its
    speaker's requests, its routines, and its runs of the days already kept. The agent's own records are not read
    for this (that takes a helper container, and the tool is also used at the speaker), so today's chat replies and
    scheduled jobs are not in it: the answer says so."""
    import asyncio
    from gateway import request_record, routines_api
    now = time.time() if now is None else now
    period = period if period in PERIODS else "week"
    store = app.get(request_record.KEY)
    rows = store.recent(request_record.KEEP_S / 86400) if store is not None else []
    mine = [r for r in rows if r["agent"] == agent and r["where"] == "speaker"]
    items = from_records(mine)
    history = app.get("activity_history")
    if history is not None:
        try:
            past, _checks, _jobs = await asyncio.to_thread(history.past, agent, first_day(period, now))
            items += from_runs(agent, past)
        except (OSError, ValueError):
            pass
    try:
        items += from_routines(agent, await asyncio.to_thread(routines_api.store(app, agent).every_run))
    except Exception:                                          # a name the settings folder refuses: no routines
        pass
    _before, since, until = window(period, now)
    return for_agent(digest(
        period=period, now=now, agents={agent: name}, items=items, links=False,
        seen={"speaker": sum(1 for r in mine if since <= r["at"] < until)},
        known_from={"speaker": min(r["at"] for r in rows)} if rows else {},
        model_days=history.model_days(first_day(period, now)) if history is not None else None))
