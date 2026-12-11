"""logos-waitlist: answer when the model is back (story D2, docs/model-downtime.md).

When the model server is off (its PC is busy with something else), the model guard answers a model request with a 503
``model_server_off`` after a minute of waiting (story D1). This plugin then:

- tells hermes not to retry that error three more times (each would wait another minute), so
  the person hears at once: "I can't answer right now: the AI computer is off ..." (the
  guard's own words). In the household group chat, once model-watch has told everyone, the
  household agent answers each message with one short line instead, so the explanation is not
  repeated under every message (docs/messages.md);
- remembers the conversation in ``/opt/data/waitlist.json`` (session id and when, no text);
- while anything is waiting, asks the guard every 30 seconds whether the model server is back
  (``LOGOS_MODEL_HEALTH_URL``, the sandbox's one rule for it);
- when it is, re-sends each waiting conversation's last message with hermes' own ``/retry``,
  oldest first and one at a time, so the model server is not flooded. A message older than 12 hours
  gets a short note instead of an answer to an old question.
- checks that the re-sent turn got its answer through. A model just loaded can loop in its
  thinking (21 Nov: twelve minutes, then hermes cut it and the person read "Your request was not
  processed"), so a re-sent turn that failed for any reason but the model being off again is
  sent once more. Only the transcript's last row is read (its role and failure mark, no text).

- in the chat, replaces hermes's own words for that failed turn ("... temporarily unavailable ...
  add a backup provider ... Your request was not processed. Send it again ...") with the one
  line above: the person need not send it again, and there is no backup provider by design
  (the brain stays local). The line is hermes's failed-turn notice, so the model never reads it.

- tells the agent, at the start of its next turn in that conversation, that its last reply failed
  and why. hermes strips its own failure notice before the model reads the conversation, so
  without this an agent asked "what happened?" guessed ("a formatting error") or redid the
  request without saying anything (evals: failed_turn_told_plainly_and_redone).

- for a scheduled job that failed because the model is off, replaces hermes's notice ("Cron 'x'
  failed: the AI model service is overloaded ... add a backup provider ... `hermes cron run`") with
  one plain line saying the job is queued until the AI computer is back (30 Nov).
  ``rerun_after_outage.py`` is what runs it again; the line follows its rules.

11 Dec: the model being off was the only failure a message survived. Two more are parked and done later now
(docs/model-downtime.md, "Busy, tested, or too slow"):

- the guard's second refusal, a 503 ``model_busy``: the model is held for a model test (for hours), or its line is
  too long. Treated exactly as off: final for the turn, one plain line to the person ("... the model is being
  tested until 14:00. I'll answer when it's done."), the conversation parked, re-sent when the guard's health says
  the model is free again (not off, not held, its line short);
- a turn that failed because the model took too long or did not answer (its caller gave up first, or the model
  hung). Nothing refused it, so nothing says so at once: the failed call is noted, and when the conversation's last
  row turns out to be hermes's failed-turn mark it is parked, the person is told in one line, and it is re-sent
  **once** when the model is next free. Never a turn that failed because the conversation was too long or the model
  got stuck repeating itself (it would fail again). Not re-sent when the person has since written again in that
  conversation or the agent has since replied (the last row is then no longer the failed-turn mark), and a re-sent
  message that fails again is not parked again (``.waitlist_resent``: when each conversation was last re-sent; a
  later failure there is parked only when the person has written since, and three times a day at most).

Re-running scheduled jobs is not done here (``rerun_after_outage.py``), nor web chat (the dashboard
re-sends its own messages). Nothing here reads or logs message text.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import sqlite3
import threading
import time
import urllib.request

import sys as _sys
_HERE = __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__)))
if _HERE not in _sys.path:                     # logos_note.py sits beside the plugins (infra/agent-plugins)
    _sys.path.insert(0, _HERE)
from logos_note import from_logos  # noqa: E402
try:                                            # 9 Dec: tells Logos what is parked (logos_parked.py, beside the plugins)
    import logos_parked as _parked  # noqa: E402
except Exception:                               # an older home without it: nothing is reported, all else as before
    _parked = None

HOME = os.environ.get("HERMES_HOME", "/opt/data")
STORE = os.path.join(HOME, "waitlist.json")
LOG = os.path.join(HOME, "logs", "waitlist.log")
POLL = 30.0                       # seconds between "is the model server back?" while something waits
MAX_AGE = 12 * 3600               # older than this: a note instead of an answer (decided 19 Nov)
# 9 Dec: the rules are Logos's (gateway/outage_rules.py), written into this home; the constants here are what an
# agent made before that keeps using.
_RULES = _parked.rules(HOME) if _parked else {}
try:
    MAX_AGE = int(_RULES.get("message_max_age_s") or MAX_AGE)
except (TypeError, ValueError):
    pass
TURN_LIMIT = 15 * 60              # longest wait for one re-sent answer before the next
RESENDS = 2                       # tries per waiting conversation: the re-send, and once more if it failed
DB = os.path.join(HOME, "state.db")
SKIP_PLATFORMS = {"cron", "api", "api_server", "cli", "local", ""}   # handled elsewhere
OFF_CODE = "model_server_off"
BUSY_CODE = "model_busy"          # the guard's second refusal (gateway/model_guard.py BUSY_CODE): held for a test, or a long line
WATCH_STATE = os.path.join(HOME, ".model_watch")
RESENT = os.path.join(HOME, ".waitlist_resent")     # {session id: [when it was re-sent, ...]}: once per message
MAYBE_MAX = 2 * 3600              # a failed call whose turn has not ended as failed by then is forgotten
RESENT_A_DAY = 3                  # re-sends of one conversation's timed-out messages in a day, whatever else

# ── the words people read, all here ───────────────────────────────────────────────────────────
OFF_REPLY = "I can't answer right now: the AI computer is off. I'll reply here as soon as it's back on."
# After model-watch's group notice (household agent only; its state file is in the same home).
NOTED_REPLY = "Noted. I'll answer this when the AI computer is back on."
EXPIRED_NOTE = ("The AI computer was off when you sent your last message, more than 12 hours ago, "
                "so I didn't answer it. Ask again if you still need it.")
# The model held for a model test (the guard says until when, as a clock time), or its line too long.
TESTING_REPLY = "I can't answer right now: the model is being tested until {until}. I'll answer when it's done."
TESTING_REPLY_NO_TIME = "I can't answer right now: the model is being tested. I'll answer when it's done."
BUSY_REPLY = "I can't answer right now: the model is busy. I'll answer when it's free."
# The household agent, once it has said the full line: one short line under each further message.
NOTED_TESTING = "Noted. I'll answer this when the model test is done."
NOTED_BUSY = "Noted. I'll answer this when the model is free."
EXPIRED_BUSY = ("The model was busy when you sent your last message, more than 12 hours ago, "
                "so I didn't answer it. Ask again if you still need it.")
# A turn that gave up waiting on the model: said once, when it is parked.
TIMEOUT_NOTE = "That took too long, so you got no answer. No need to send it again: I'll try once more when the model is free."
# Why a reply failed, for the agent's next turn (FAILED_NOTE) and the log.
WAS_OFF = "the AI computer was off"
WAS_TESTING = "the model was being tested"
WAS_BUSY = "the model was busy"
STUCK = "the model got stuck repeating itself and was stopped"
TOO_LONG = "the conversation was too long for the model at that moment"
TOO_SLOW = "the model took too long to answer"
NO_ANSWER = "the model did not answer"
WAIT_CAUSES = (WAS_OFF, WAS_TESTING, WAS_BUSY)      # refused by the guard: the error hook parks these itself
RESEND_CAUSES = (TOO_SLOW, NO_ANSWER)               # parked and re-sent once; never STUCK or TOO_LONG
# A scheduled job that could not get the model: (what is the matter, when it runs).
JOB_WHY = {"off": ("the AI computer is off", "it's back on"), "testing": ("the model is being tested", "the test is done"),
           "busy": ("the model is busy", "it's free"), "timeout": ("the model took too long", "it's free")}
NOTED_FOR = {"testing": 12 * 3600.0, "busy": 1800.0}   # how long the household agent's short line stands in for the full one

# Marks that tell why a failure happened (the same tuples as logos_parked.py; a test holds them together).
OFF_MARKS = (OFF_CODE, "the AI computer is off", "LM Studio isn't running")
TESTING_MARKS = ("model_busy_testing", "can't answer right now: the model is being tested")
BUSY_MARKS = ("model_busy_line", BUSY_CODE, "can't answer right now: the model is busy")
_UNTIL = re.compile(r"being tested until ([0-2]?\d:[0-5]\d)")


def off_reply() -> str:
    """The short line once the group has been told the AI computer is off; the full one otherwise."""
    try:
        with open(WATCH_STATE) as f:
            if json.load(f).get("told"):
                return NOTED_REPLY
    except (OSError, ValueError, AttributeError):
        pass
    return OFF_REPLY


def busy_reason(*texts) -> str:
    """"testing" or "busy" when a failure's text is the guard's ``model_busy`` refusal (its code or its words)."""
    text = " ".join(str(t or "") for t in texts)
    if any(m in text for m in TESTING_MARKS):
        return "testing"
    return "busy" if any(m in text for m in BUSY_MARKS) else ""


def busy_until(*texts) -> str:
    """Until when the model is tested, as the guard said it ("14:00"); "" when it gave no time."""
    m = _UNTIL.search(" ".join(str(t or "") for t in texts))
    return m.group(1) if m else ""


def busy_reply(reason: str, until: str = "") -> str:
    """The full line for the guard's ``model_busy`` refusal."""
    if reason == "testing":
        return TESTING_REPLY.format(until=until) if until else TESTING_REPLY_NO_TIME
    return BUSY_REPLY


_said: dict = {}                  # reason -> {"until", "at"}: the household agent said the full line then


def busy_line(reason: str, until: str = "", now: float = 0.0) -> str:
    """What the chat shows for a turn refused as busy: the full line; from the household agent (the one whose
    home has model-watch's file), once it has said that, one short line under each further message, as when the
    AI computer is off."""
    now = now or time.time()
    if not os.path.exists(WATCH_STATE):
        return busy_reply(reason, until)
    last = _said.get(reason)
    if last and last["until"] == until and now - last["at"] < NOTED_FOR.get(reason, 0):
        return NOTED_TESTING if reason == "testing" else NOTED_BUSY
    _said[reason] = {"until": until, "at": now}
    return busy_reply(reason, until)


_lock = threading.Lock()
_state = {"gateway": None, "loop": None, "task": None}


def _log(event: str, **fields) -> None:
    fields.update(at=time.strftime("%Y-%m-%d %H:%M:%S"), event=event)
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(fields, default=str) + "\n")
    except OSError:
        pass


def load() -> dict:
    try:
        with open(STORE, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save(waiting: dict) -> None:
    tmp = STORE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(waiting, f)
    os.replace(tmp, STORE)
    _tell_logos()


def _tell_logos() -> None:
    """The list changed: Logos hears of it shortly, on another thread (never holds up a turn)."""
    if _parked is not None:
        try:
            _parked.poke(HOME)
        except Exception:
            pass


def is_off(*texts) -> bool:
    return any(OFF_CODE in str(t or "") for t in texts)


def add(session_id: str, platform: str, now: float, why: str = "off") -> bool:
    """Remember a conversation that could not be answered. True when it was not waiting yet. ``why``: "off",
    "testing", "busy" (the guard refused it) or "timeout" (it gave up waiting); kept only when it is not "off"."""
    if not session_id or platform in SKIP_PLATFORMS:
        return False
    with _lock:
        waiting = load()
        if session_id in waiting:
            return False
        waiting[session_id] = {"platform": platform, "since": now, **({"why": why} if why != "off" else {})}
        save(waiting)
    return True


def model_back(url: str = "") -> bool:
    """Is the model free for what waits: its server answering, not held for a model test, its line not long (the
    guard's ``busy``; a guard from before 11 Dec says nothing of that)."""
    url = url or os.environ.get("LOGOS_MODEL_HEALTH_URL", "")
    if not url:
        try:
            env = dict(l.strip().split("=", 1) for l in open(os.path.join(HOME, ".env"))
                       if "=" in l and not l.startswith("#"))
            url = env.get("LOGOS_MODEL_HEALTH_URL", "")
        except OSError:
            return False
    try:
        with urllib.request.urlopen(url, timeout=10) as r:
            health = json.load(r)
        return not health.get("model_server_off", True) and not health.get("busy")
    except Exception:
        return False


# ── hooks ────────────────────────────────────────────────────────────────────

def _classify(status_code=None, error_code="", error_message="", error_body=None, **_):
    """The guard's "model off" is final for this turn: no retries, the guard's words to the person."""
    if status_code != 503:
        return None
    texts = (error_code, error_message, json.dumps(error_body or {}))
    if is_off(*texts):
        return {"reason": "overloaded", "retryable": False, "should_fallback": False,
                "message": off_reply()}
    busy = busy_reason(*texts)
    if busy:                          # held for a model test, or the line too long: as final as off, and parked
        return {"reason": "overloaded", "retryable": False, "should_fallback": False,
                "message": busy_reply(busy, busy_until(*texts))}
    return None


_maybe: dict = {}                 # session id -> {"platform", "at"}: a failed call that may end its turn (see _confirm)


def _on_error(session_id="", platform="", status_code=None, error=None, **_):
    _remember_failure(session_id, status_code, error)
    message = (error or {}).get("message")
    kind = ("off" if is_off(message) else busy_reason(message)) if status_code == 503 else ""
    if kind:
        _maybe.pop(session_id, None)
        if add(session_id, str(platform or ""), time.time(), kind):
            _log("waiting", session=session_id[:16], platform=platform, why=kind)
    elif session_id and str(platform or "") not in SKIP_PLATFORMS and why(status_code, error) in RESEND_CAUSES:
        # Too slow, or no answer: hermes may still ask again and get one. Whether the turn ended as failed is
        # seen in the transcript later (_confirm); a call that succeeds meanwhile forgets this.
        _maybe[session_id] = {"platform": str(platform or ""), "at": time.time()}
    else:
        return
    loop = _state["loop"]
    if loop is not None:
        loop.call_soon_threadsafe(_ensure_watcher)


async def _on_dispatch(event=None, gateway=None, **_):
    if gateway is not None:
        _state["gateway"] = gateway
        _state["loop"] = asyncio.get_running_loop()
        _ensure_watcher()
    return None


# ── the watcher ──────────────────────────────────────────────────────────────

def _ensure_watcher() -> None:
    task = _state["task"]
    if (task is None or task.done()) and (load() or _maybe) and _state["gateway"] is not None:
        _state["task"] = asyncio.get_running_loop().create_task(_watch())


async def _busy(gateway) -> bool:
    return bool(getattr(gateway, "_running_agents", None))


def last_turn_failed(session_id: str, db: str = "") -> str:
    """Why the conversation's last turn failed, in plain words; "" when it was answered.

    hermes closes a failed turn with an assistant row marked ``failed_turn`` (its metadata holds
    the error). Only that row's role and marks are read, never message text."""
    try:
        con = sqlite3.connect(f"file:{db or DB}?mode=ro", uri=True, timeout=5)
        try:
            row = con.execute("SELECT role, display_kind, display_metadata FROM messages "
                              "WHERE session_id = ? ORDER BY id DESC LIMIT 1", (session_id,)).fetchone()
        finally:
            con.close()
    except sqlite3.Error:
        return ""                     # cannot tell: do not send it again on a guess
    if not row or row[0] != "assistant" or row[1] != "failed_turn":
        return ""
    try:
        error = str((json.loads(row[2] or "{}") or {}).get("error") or "")
    except (ValueError, AttributeError):
        error = ""
    return why(error={"message": error})


def _last_failed_since(session_id: str, since: float, db: str = "") -> str:
    """As :func:`last_turn_failed`, but only for a failed-turn row written at or after ``since`` (an older one is
    another turn's). "" when it cannot tell."""
    try:
        con = sqlite3.connect(f"file:{db or DB}?mode=ro", uri=True, timeout=5)
        try:
            row = con.execute("SELECT role, display_kind, display_metadata, timestamp FROM messages "
                              "WHERE session_id = ? ORDER BY id DESC LIMIT 1", (session_id,)).fetchone()
        finally:
            con.close()
    except sqlite3.Error:
        return ""
    try:
        if not row or row[0] != "assistant" or row[1] != "failed_turn" or float(row[3] or 0) < since:
            return ""
        error = str((json.loads(row[2] or "{}") or {}).get("error") or "")
    except (TypeError, ValueError, AttributeError):
        return ""
    return why(error={"message": error})


def _written_since(session_id: str, since: float, db: str = ""):
    """How many messages the person's side has in the conversation after ``since`` (a count, never text); None when
    it cannot tell."""
    try:
        con = sqlite3.connect(f"file:{db or DB}?mode=ro", uri=True, timeout=5)
        try:
            return int(con.execute("SELECT count(*) FROM messages WHERE session_id = ? AND role = 'user' AND timestamp > ? "
                                   "AND coalesce(display_kind, '') = ''", (session_id, since)).fetchone()[0])
        finally:
            con.close()
    except (sqlite3.Error, TypeError, ValueError):
        return None


def _resent() -> dict:
    try:
        with open(RESENT, encoding="utf-8") as f:
            got = json.load(f)
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def mark_resent(session_id: str, now: float) -> None:
    """This conversation's last message is being re-sent now (times only; a day is kept)."""
    got = {k: [t for t in v if isinstance(t, (int, float)) and now - t < 86400] for k, v in _resent().items() if isinstance(v, list)}
    got = {k: v for k, v in got.items() if v}
    got.setdefault(session_id, []).append(now)
    try:
        with open(RESENT + ".tmp", "w", encoding="utf-8") as f:
            json.dump(got, f)
        os.replace(RESENT + ".tmp", RESENT)
    except OSError:
        pass


def may_resend(session_id: str, now: float, written=_written_since) -> bool:
    """May a timed-out turn of this conversation be parked for a re-send? Once per message: not when its last
    message was itself a re-send (nothing written by the person since: only the re-sent message is newer), and
    never more than RESENT_A_DAY times a day."""
    times = [t for t in _resent().get(session_id) or [] if isinstance(t, (int, float)) and now - t < 86400]
    if not times:
        return True
    if len(times) >= RESENT_A_DAY:
        return False
    n = written(session_id, max(times))
    return n is not None and n >= 2       # the re-sent message itself is one


async def confirm(gateway, now: float, send_note, busy, failed=None, may=may_resend) -> list:
    """The failed calls noted by the error hook: one whose turn has ended as failed (the conversation's last row is
    hermes's failed-turn mark, written since) because the model was too slow or did not answer is parked, and the
    person told once. Looked at only while no turn runs. Returns what was done."""
    done = []
    if not _maybe or await busy(gateway):
        return done
    failed = failed or _last_failed_since
    for session_id, item in list(_maybe.items()):
        cause = failed(session_id, item["at"] - 5)
        if not cause:
            if now - item["at"] > MAYBE_MAX:
                _maybe.pop(session_id, None)       # answered after all, or nothing to tell by
            continue
        _maybe.pop(session_id, None)
        if cause not in RESEND_CAUSES:            # refused by the guard (parked already), or it would fail again
            continue
        if not may(session_id, now):
            done.append((session_id, "not again"))
            continue
        if add(session_id, item["platform"], item["at"], "timeout"):
            done.append((session_id, "parked"))
            origin = gateway._gateway_session_origin_for_id(session_id)
            try:
                if origin is not None:
                    await send_note(gateway, origin, TIMEOUT_NOTE)
            except Exception:
                pass
    return done


async def _wait_for_turn(gateway, busy, sleep) -> None:
    waited = 0.0
    await sleep(5)
    while await busy(gateway) and waited < TURN_LIMIT:
        await sleep(5)
        waited += 5


async def answer_waiting(gateway, now: float, send_retry, send_note, busy, sleep=asyncio.sleep,
                         failed=last_turn_failed) -> list:
    """Answer every waiting conversation, oldest first, one at a time. Returns what was done."""
    done = []
    for session_id, item in sorted(load().items(), key=lambda kv: kv[1].get("since", 0)):
        # Off the list first: if the model drops out again during the answer, the error hook
        # puts it back, and that must not be undone here afterwards.
        with _lock:
            waiting = load()
            waiting.pop(session_id, None)
            save(waiting)
        origin = gateway._gateway_session_origin_for_id(session_id)
        parked_for = item.get("why") or "off"
        try:
            if origin is None:
                done.append((session_id, "gone"))
            elif now - float(item.get("since", now)) > MAX_AGE:
                await send_note(gateway, origin, EXPIRED_NOTE if parked_for == "off" else EXPIRED_BUSY)
                done.append((session_id, "too old"))
            elif parked_for == "timeout":
                # Nothing refused this one: it gave up waiting. Sent again once, and only if the conversation still
                # ends with that failed turn (the person has not written again, the agent has not replied since).
                if failed(session_id) not in RESEND_CAUSES:
                    done.append((session_id, "answered since"))
                    continue
                mark_resent(session_id, time.time())
                await send_retry(gateway, origin)
                await _wait_for_turn(gateway, busy, sleep)
                cause = "" if session_id in load() else failed(session_id)
                done.append((session_id, "waits again" if session_id in load() else f"failed: {cause}" if cause else "retried"))
            else:
                outcome = "retried"
                for attempt in range(1, RESENDS + 1):
                    mark_resent(session_id, time.time())   # a re-sent turn that times out is not parked a second time
                    await send_retry(gateway, origin)
                    await _wait_for_turn(gateway, busy, sleep)
                    if session_id in load():
                        outcome = "off again"        # the error hook put it back on the list
                        break
                    cause = failed(session_id)
                    if cause in WAIT_CAUSES:
                        outcome = "off again"
                        break
                    if not cause:
                        outcome = "retried" if attempt == 1 else "retried twice"
                        break
                    outcome = f"failed: {cause}"
                done.append((session_id, outcome))
        except Exception as e:
            done.append((session_id, f"failed: {type(e).__name__}"))
    return done


async def _send_retry(gateway, origin) -> None:
    from gateway.platforms.event import MessageEvent, MessageType
    adapter = gateway._delivery_adapter_for(origin)
    if adapter is None:
        raise RuntimeError("no adapter")
    await adapter.handle_message(MessageEvent(text="/retry", message_type=MessageType.TEXT, source=origin))


async def _send_note(gateway, origin, text: str = EXPIRED_NOTE) -> None:
    adapter = gateway._delivery_adapter_for(origin)
    if adapter is None:
        raise RuntimeError("no adapter")
    await adapter.send(origin.chat_id, text)


async def _watch() -> None:
    gateway = _state["gateway"]
    _log("watching", waiting=len(load()))
    while load() or _maybe:
        await asyncio.sleep(POLL)
        try:
            for session_id, outcome in await confirm(gateway, time.time(), _send_note, _busy):
                _log("too slow", session=session_id[:16], outcome=outcome)
        except Exception as e:                      # never ends the watching
            _log("confirm failed", error=type(e).__name__)
        if not load() or not await asyncio.to_thread(model_back):
            continue
        _log("model back", waiting=len(load()))
        for session_id, outcome in await answer_waiting(gateway, time.time(), _send_retry, _send_note, _busy):
            _log("answered", session=session_id[:16], outcome=outcome)


# ── the chat line for a turn that failed because the model is off, held or busy ─────────────


def off_failure(*texts) -> bool:
    """True when a failed turn's text says the model server is off (the guard's words or code)."""
    return any(mark in str(t or "") for t in texts for mark in OFF_MARKS)


def patch_failed_turn_notice() -> bool:
    """For a turn that failed because the model is off, the chat shows only :func:`off_reply`; for one the guard
    refused as busy, only :func:`busy_line`."""
    try:
        from gateway.run_turn_persistence import GatewayTurnPersistenceMixin as Mixin
    except Exception:
        return False
    original = Mixin._hmwa_add_failed_turn_notice
    if getattr(original, "_logos_waitlist", False):
        return True

    def _hmwa_add_failed_turn_notice(self, response, notice):
        if off_failure(response):
            return off_reply()
        busy = busy_reason(response)
        if busy:
            return busy_line(busy, busy_until(response))
        return original(self, response, notice)

    _hmwa_add_failed_turn_notice._logos_waitlist = True
    Mixin._hmwa_add_failed_turn_notice = _hmwa_add_failed_turn_notice
    return True


# ── a scheduled job stopped by the outage ─────────────────────────────────────

# Jobs rerun_after_outage.py does not queue (its NOT_QUEUED; kept the same by a test).
NOT_QUEUED = tuple(_RULES.get("not_queued") or ("morning-briefing", "morning-briefing-weekend", "noticeboard-check", "noticeboard-urgent"))


def job_notice(job: dict, reason: str = "off") -> str:
    """The chat line for a scheduled job that could not get the model: queued until it is free (or, for a job that
    is never run again, left for its next scheduled time). ``reason``: "off", "testing", "busy" or "timeout"."""
    name = str(job.get("name") or "A scheduled job")
    matter, when = JOB_WHY.get(reason) or JOB_WHY["off"]
    if name in NOT_QUEUED:
        return (f"⏸️ '{name}' didn't run: {matter}. "
                "It will run again at its next scheduled time.")
    if name == "consolidate":
        return (f"⏸️ 'consolidate' is queued: {matter}. It will run as soon as {when} "
                "(if that's before 09:00), otherwise tonight.")
    return (f"⏸️ '{name}' is queued: {matter}. It will run as soon as {when} "
            "today; nothing to do.")


def job_off_notice(job: dict) -> str:
    """The chat line for a scheduled job that could not run because the AI computer is off."""
    return job_notice(job, "off")


def job_reason(job: dict, error) -> str:
    """Why a scheduled job's failure means it is queued ("off", "testing", "busy", "timeout"), or "" when it is
    not: as rerun_after_outage.py decides (logos_parked.failure_reason), a timed-out job once a day."""
    if off_failure(error) or is_off(error):
        return "off"
    busy = busy_reason(error)
    if busy or _parked is None:
        return busy
    if _parked.failure_reason(error) != "timeout":
        return ""
    try:                              # already run again today after a timeout: hermes's own notice stands
        with open(os.path.join(HOME, ".rerun_after_outage"), encoding="utf-8") as f:
            done = set(f.read().splitlines())
    except OSError:
        done = set()
    return "" if _parked.once_key((job or {}).get("id"), time.strftime("%Y-%m-%d")) in done else "timeout"


def patch_cron_failure_notice() -> bool:
    """A job that failed for want of the model: :func:`job_notice` instead of hermes's notice."""
    try:
        import cron.scheduler as scheduler
    except Exception:
        return False
    original = getattr(scheduler, "_summarize_cron_failure_for_delivery", None)
    if original is None:
        return False
    if getattr(original, "_logos_waitlist", False):
        return True

    def _summarize_cron_failure_for_delivery(job, error):
        reason = "" if (job or {}).get("no_agent") else job_reason(job or {}, error)
        if reason:
            return job_notice(job or {}, reason)
        return original(job, error)

    _summarize_cron_failure_for_delivery._logos_waitlist = True
    scheduler._summarize_cron_failure_for_delivery = _summarize_cron_failure_for_delivery
    return True


# ── a note for the next turn after a failed one ───────────────────────────────

FAILED: dict = {}                 # session id -> {"why": ..., "at": ...}; a success clears it
NOTE_MAX_AGE = 12 * 3600
FAILED_NOTE = ("Your previous reply in this conversation failed "
               "before it reached them ({why}); they only saw \"Your request was not processed\". "
               "If they ask what happened, start with one plain sentence saying so. Then, in this same "
               "reply, do what they asked before it failed, without asking them to send it again.")


def why(status_code=None, error=None) -> str:
    """The failure in a few plain words, from what hermes reports."""
    raw = str((error or {}).get("message") or "") + " " + str((error or {}).get("type") or "")
    text = raw.lower()
    if is_off(raw) or off_failure(raw):
        return WAS_OFF
    busy = busy_reason(raw)
    if busy:
        return WAS_TESTING if busy == "testing" else WAS_BUSY
    if "repetition" in text or "runaway" in text:
        return STUCK
    if "context size" in text or "context length" in text or "too long" in text:
        return TOO_LONG
    if "timeout" in text or "timed out" in text or "stale" in text:
        return TOO_SLOW
    return NO_ANSWER


def _remember_failure(session_id="", status_code=None, error=None, **_):
    if session_id:
        FAILED[session_id] = {"why": why(status_code, error), "at": time.time()}


def _forget_failure(session_id="", **_):
    FAILED.pop(session_id, None)
    _maybe.pop(session_id, None)      # the model answered after all: that call's failure did not end the turn


def _note_for_next_turn(session_id="", **_):
    item = FAILED.pop(session_id, None) if session_id else None
    if item and time.time() - item["at"] < NOTE_MAX_AGE:
        return {"context": from_logos(FAILED_NOTE.format(why=item["why"]))}
    return None


def register(ctx):
    _tell_logos()                 # once at start: Logos learns this agent reports (sent only if new or changed)
    patch_failed_turn_notice()
    patch_cron_failure_notice()
    ctx.register_hook("post_api_request", _forget_failure)
    ctx.register_hook("pre_llm_call", _note_for_next_turn)
    ctx.register_hook("transform_api_error_classification", _classify)
    ctx.register_hook("api_request_error", _on_error)
    ctx.register_hook("pre_gateway_dispatch", _on_dispatch)
