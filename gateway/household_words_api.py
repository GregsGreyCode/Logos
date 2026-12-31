"""Settings › Household words, and getting the list to every speech-to-text path (28 Nov).

* ``GET /api/v2/household-words``: ``{words: [{word, heard_as, note?, source?}]}``: the saved words,
  then the ones that join by themselves (``source``: ``person`` or ``agent``).
* ``PUT /api/v2/household-words`` ``{words: [...]}``: the whole saved list. Anyone in the household may change it.
  Words with nothing heard and no note that would join by themselves anyway are not kept.

**Each household its own list** (4 Dec; docs/households.md). Every request is for the signed-in person's household
(``?household=<id>``: another one, for whoever manages Logos or that household's admin); someone in no household
(where there are households) has none to see or change. The words that join by themselves are that household's
people and agents; the names known automatically, those from that household. With no households at all there is one
list, as before. The first household's list is the file it always was (household_words.path).
* ``POST /api/v2/household-words/fix`` ``{heard, word}`` (4 Dec): one word put right from the chat (a voice
  note's transcript, "Always"): ``heard`` joins the word's "heard as" (the word is added if it is not
  there). ``{heard, word, undo: true, created, moved_from}`` takes it back.
* ``GET /api/v2/household-words/names``: the names known automatically (see :func:`gather`), those from
  this person's household only, and those left out; ``POST`` ``{name, leave_out}`` leaves one out or
  takes it back.

The list itself is :mod:`gateway.household_words`. Every minute, and at once after a change,
:func:`sync` sends it where it is used, each only when it changed (the house speaker's
speech-to-text every time: it keeps the list in memory only):

- the house speaker's speech-to-text (``logos-stt``, its HTTP door on 127.0.0.1, with its token): the speaker's
  household's list (speaker_button.speaker_household_of);
- the voice service for voice notes and dictation (``logos-voice``: ``words.json`` in its volume): every household's,
  and which household each agent is in;
- every agent (``logos-words.json`` in its home, read by the ``logos-household-words`` plugin on
  each turn: one line, "Names here: …"): its own household's.

No container is restarted for a change.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import hashlib
import json
import logging
import os
import re
import time
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from gateway import household_words as hw

logger = logging.getLogger(__name__)

PATH = "/api/v2/household-words"
INTERVAL_S = 60
_TASKS: set = set()
AGENT_FILE = "logos-words.json"          # in each agent's home, read by infra/agent-plugins/logos-household-words


# ── the words that join by themselves ────────────────────────────────────────────────────────

def people_words(env: Optional[Mapping[str, str]] = None) -> List[str]:
    """Each person's first name (the first word of their display name). Blocking; [] on trouble."""
    out = []
    for r in _people_rows(os.environ if env is None else env):
        shown = str(r.get("display_name") or "").split()
        if shown and shown[0] not in out:
            out.append(shown[0])
    return out


def agent_words(agents: Mapping[str, Mapping[str, Any]]) -> List[str]:
    """What the agents are called aloud: a name of their own ("Wren", not "Wren's agent" or
    "Household agent") and the name the speaker wakes to."""
    out: List[str] = []
    for a in agents.values():
        shown = str(a.get("display_name") or "").strip()
        names = [str(a.get("speaker_name") or "").strip()]
        if shown and len(shown.split()) == 1 and "'" not in shown and "’" not in shown:
            names.insert(0, shown)
        for n in names:
            if n and n not in out:
                out.append(n)
    return out


def _agents(runtime: Any) -> Dict[str, Mapping[str, Any]]:
    out: Dict[str, Mapping[str, Any]] = {}
    for name in runtime.defined() if runtime is not None else []:
        try:
            out[name] = runtime.load(name)
        except Exception:
            continue
    return out


def _where(env: Mapping[str, str], agents: Mapping[str, Mapping[str, Any]]) -> Any:
    """Who is in which household (households.Where); None on trouble. ``.homes`` None: no households (one list)."""
    from gateway import households
    try:
        return households.Where(env, agents)
    except Exception:
        return None


def _walls(where: Any) -> bool:
    return where is not None and where.homes is not None


def household_ids(env: Mapping[str, str], agents: Mapping[str, Mapping[str, Any]]) -> List[str]:
    """Every household's id, the first first; [] with no households (one list)."""
    from gateway import households
    try:
        data = households.current(env, agents)
    except Exception:
        data = None
    ids = [str(h["id"]) for h in (data or {}).get("households") or [] if isinstance(h, dict) and h.get("id")]
    return sorted(ids, key=lambda h: (h != households.FIRST, h))


def auto(runtime: Any, household: Optional[str] = None, where: Any = None,
         agents: Optional[Mapping[str, Mapping[str, Any]]] = None) -> List[Dict[str, Any]]:
    """The words that join by themselves: people's first names and the agents' names; with households, only
    ``household``'s people and agents."""
    env = runtime.env if runtime is not None else os.environ
    agents = _agents(runtime) if agents is None else agents
    if where is None:
        where = _where(env, agents) if household else None
    if not _walls(where):
        return hw.defaults(people_words(env), agent_words(agents))
    people: List[str] = []
    for r in _people_rows(env):
        shown = str(r.get("display_name") or "").split()
        if shown and shown[0] not in people and where.person(r.get("username")) == household:
            people.append(shown[0])
    mine = {n: a for n, a in agents.items() if household and where.agent(n) == household}
    return hw.defaults(people, agent_words(mine))


def listing(runtime: Any, env: Optional[Mapping[str, str]] = None, household: Optional[str] = None, where: Any = None,
            agents: Optional[Mapping[str, Mapping[str, Any]]] = None) -> List[Dict[str, Any]]:
    """Blocking: a household's saved words (with no households, the one list), then the automatic ones."""
    env = (runtime.env if runtime is not None else os.environ) if env is None else env
    return hw.merged(hw.load(hw.path(env, household)), auto(runtime, household, where, agents))


def keepable(entries: Any, automatic: List[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """What a PUT keeps: an automatic word only once something was added to it."""
    joined = {e["word"].casefold() for e in automatic}
    return [e for e in hw.clean(entries) if e["heard_as"] or e.get("note") or e["word"].casefold() not in joined]


# ── names known automatically (4 Dec) ────────────────────────────────────────────────────────
# People's names, the agents' names and the names they wake to, birthdays and anniversaries, and the places in
# the household's calendars: names Logos has already, so speech-to-text spells them right without anyone typing
# them in (household_words.fix_names; Whisper's hotwords). Worked out here every hour (and when the household words
# change), held in memory, sent with the words; never logged (the log has how many). Each name keeps the
# households it came from, so Settings shows a household only its own.

NAMES_EVERY_S = 3600
NAMES_GATHER_MAX = 1000                  # before the ones left out and the cap (household_words.MAX_NAMES)
CALENDAR_BACK_DAYS = 60                  # places from the last two months and the year ahead; birthdays all year
CALENDAR_AHEAD_DAYS = 366
CALENDAR_STEP_DAYS = 90                  # the calendar service reads 92 days at a time at most
NAME_FROM = ("person", "agent", "birthday", "anniversary", "place")
_BIRTHDAY_WORDS = re.compile(r"(?i)(['’]s\s+)?\b(birthday|bday|b-day|anniversaire|anniversary)\b(\s+(of|de|d['’]))?[:\s-]*")


def proper_words(text: str, drop_common: bool = True) -> List[str]:
    """The words of ``text`` that look like a name: a capital first, then not all capitals, 3-30 letters
    (a possessive's 's dropped); without the common words (and so 4 letters at least: the common-words
    list has no shorter ones) unless ``drop_common`` is False."""
    out: List[str] = []
    for m in hw.WORD_RE.finditer(str(text or "")):
        w = m.group(0)
        if len(w) > 4:
            w = hw._POSSESSIVE.sub("", w)
        if not (4 if drop_common else 3) <= len(w) <= 30 or not w[0].isupper() or w.isupper():
            continue
        if drop_common and hw.is_common(w):
            continue
        out.append(w)
    return out


def birthday_words(ev: Mapping[str, Any]) -> List[str]:
    """Whose birthday: the name the calendar service marked, else the title without "'s birthday"."""
    marked = str(ev.get("birthday") or "").strip()
    if marked:
        return proper_words(marked, drop_common=False)
    return proper_words(_BIRTHDAY_WORDS.sub(" ", str(ev.get("title") or "")), drop_common=False)


def event_names(ev: Mapping[str, Any]) -> List[Tuple[str, str]]:
    """``[(name, from)]`` in one calendar event: whose birthday, the names in an anniversary, and the place
    (its LOCATION only, never the title or notes of an ordinary event)."""
    cal = str(ev.get("calendar") or "")
    out: List[Tuple[str, str]] = []
    if cal == "birthdays" or ev.get("birthday"):
        out += [(w, "birthday") for w in birthday_words(ev)]
    elif cal == "anniversaries" or ev.get("anniversary"):
        out += [(w, "anniversary") for w in proper_words(_BIRTHDAY_WORDS.sub(" ", str(ev.get("anniversary") or ev.get("title") or "")))]
    out += [(w, "place") for w in proper_words(str(ev.get("location") or ""))]
    return out


def _people_rows(env: Mapping[str, str]) -> List[Mapping[str, Any]]:
    from gateway import agent_runtime as ar
    rows: List[Mapping[str, Any]] = []
    try:
        import gateway.auth.db as auth_db
        rows = list(auth_db.list_users(page=1, limit=1000)[0])
    except Exception as e:
        logger.info("household words: the accounts could not be read (%s)", type(e).__name__)
    try:
        rows += ar.household_members(env)
    except Exception:
        pass
    return rows


def calendar_events(runtime: Any, usernames: Sequence[str], post: Optional[Callable[..., Any]] = None,
                    today: Optional[dt.date] = None) -> List[Tuple[str, Mapping[str, Any]]]:
    """``[(username, event)]``: what each person may read in the calendars (their own read-only key, as the
    Calendar screen), from two months back to a year ahead, each event once. [] without a calendar."""
    from gateway import calendar_host, home
    try:
        host = calendar_host.CalendarHost(runtime)
        url = host.service_url()
    except Exception:
        return []
    post = post or home._post
    today = today or dt.date.today()
    out: List[Tuple[str, Mapping[str, Any]]] = []
    seen = set()
    for user in usernames:
        token = host.reader_token(user)
        if not token:
            continue
        start = today - dt.timedelta(days=CALENDAR_BACK_DAYS)
        while start < today + dt.timedelta(days=CALENDAR_AHEAD_DAYS):
            end = start + dt.timedelta(days=CALENDAR_STEP_DAYS - 1)
            try:
                got = home.rpc_result(post(url, home._call("list_events", {"start": start.isoformat(), "end": end.isoformat()}), token))
            except Exception as e:
                logger.info("household words: a calendar could not be read (%s)", type(e).__name__)
                break
            for ev in got.get("events") or []:
                if ev.get("private") or ev.get("hidden"):
                    continue            # a private event is for its person alone: never a word of it in a household-wide list
                key = (user, str(ev.get("title") or ""), str(ev.get("start") or ""), str(ev.get("location") or ""))
                if key not in seen:
                    seen.add(key)
                    out.append((user, ev))
            start = end + dt.timedelta(days=1)
    return out


def gather(runtime: Any, env: Optional[Mapping[str, str]] = None, post: Optional[Callable[..., Any]] = None,
           today: Optional[dt.date] = None) -> List[Dict[str, Any]]:
    """Blocking. ``[{"name", "from", "homes"}]``: the names known automatically, people's first, then the
    agents', birthdays, anniversaries and places (the most used first), each once. ``homes``: the households
    it came from, or None when it is everyone's (no households here)."""
    from gateway import households
    env = (runtime.env if runtime is not None else os.environ) if env is None else env
    agents = _agents(runtime)
    try:
        walls = households.homes(env, agents)
    except Exception:
        walls = None
    home_of = (lambda user: None) if walls is None else (lambda user: walls.get(str(user).lower()))
    found: Dict[str, Dict[str, Any]] = {}
    places: Dict[str, int] = {}

    def add(name: str, source: str, hid: Optional[str]) -> None:
        name = hw._text(name, hw.MAX_LEN).strip()
        if len(name) < 2 or len(found) >= NAMES_GATHER_MAX:
            return
        k = hw._key(name)
        rec = found.setdefault(k, {"name": name, "from": source, "homes": None if walls is None else []})
        if source == "place":
            places[k] = places.get(k, 0) + 1
        if rec["homes"] is not None and hid and hid not in rec["homes"]:
            rec["homes"].append(hid)

    users: List[str] = []
    for r in _people_rows(env):
        user = str(r.get("username") or "").lower()
        for w in proper_words(str(r.get("display_name") or "").title() if str(r.get("display_name") or "").islower()
                              else str(r.get("display_name") or ""), drop_common=False):
            add(w, "person", home_of(user))
        if user and user not in users:
            users.append(user)
    for name, a in agents.items():
        hid = households.agent_home(a) or next((home_of(o) for o in a.get("owners") or [] if home_of(o)), None)
        for w in agent_words({name: a}):
            add(w, "agent", hid)
        for wake in a.get("speaker_wake") or [] if isinstance(a.get("speaker_wake"), list) else []:
            for w in proper_words(str(wake), drop_common=False):
                if w.casefold() not in ("hey", "ok", "okay", "hi"):
                    add(w, "agent", hid)
    for user, ev in calendar_events(runtime, users, post=post, today=today):
        for w, source in event_names(ev):
            add(w, source, home_of(user))
    order = {s: i for i, s in enumerate(NAME_FROM)}
    recs = list(found.values())
    recs.sort(key=lambda r: (order.get(r["from"], 9), -places.get(hw._key(r["name"]), 0) if r["from"] == "place" else 0))
    return recs


def for_services(records: Sequence[Mapping[str, Any]], excluded: Sequence[str],
                 entries: Sequence[Mapping[str, Any]] = ()) -> List[str]:
    """The names sent to speech-to-text: not left out, not a household word or one of their "heard as" (the
    household words win), 300 at most."""
    out = [r["name"] for r in records if not _left_out(r["name"], excluded)]
    manual = set(hw.variants(entries)) | {hw._key(e.get("word") or "") for e in entries}
    return hw.clean_names([n for n in out if hw._key(n) not in manual])


def _left_out(name: str, excluded: Sequence[str]) -> bool:
    return hw._key(name) in {hw._key(x) for x in excluded}


def shown_to(records: Sequence[Mapping[str, Any]], hid: Optional[str]) -> List[Mapping[str, Any]]:
    """What one person sees in Settings: names that are everyone's, or from their own household."""
    return [r for r in records if r.get("homes") is None or (hid and hid in r["homes"])]


def known_names(app: Any, refresh: bool = False) -> List[Dict[str, Any]]:
    """Blocking: the names known automatically, worked out again once an hour (or when asked)."""
    cache = app.get("household_names")
    if cache is None:
        cache = {}
    if refresh or "names" not in cache or time.monotonic() - cache.get("at", 0) >= NAMES_EVERY_S:
        try:
            recs = gather(_runtime(app))
        except Exception as e:
            logger.warning("household words: the names known automatically could not be worked out (%s)", type(e).__name__)
            recs = cache.get("names") or []
        cache.update(at=time.monotonic(), names=recs)
    return cache["names"]


# ── sending it where it is used ──────────────────────────────────────────────────────────────

def _digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _speaker_home(runtime: Any, env: Mapping[str, str]) -> Optional[str]:
    from gateway import speaker_button
    try:
        return speaker_button.speaker_household_of(runtime, env)
    except Exception:
        return None


def sync(runtime: Any, sent: Dict[str, str], env: Optional[Mapping[str, str]] = None,
         stt_send: Optional[Callable[[List[Dict[str, Any]], List[str]], Any]] = None,
         voice_write: Optional[Callable[..., Any]] = None,
         agent_volume: Optional[Callable[[str], bool]] = None,
         names: Optional[Sequence[Mapping[str, Any]]] = None,
         speaker: Any = "auto") -> Dict[str, Any]:
    """Blocking. Send the lists where they are used, with the names known automatically (``names``, from
    :func:`gather`) to speech-to-text; ``sent`` (kept by the caller) remembers what each place last got, so
    only changes go out. With households, each household's own: the speaker gets its household's (``speaker``: its
    id; worked out when not given), each agent its own household's, the voice service all of them. Returns what was
    done, for the log and the tests (counts, never the names)."""
    env = (runtime.env if runtime is not None else os.environ) if env is None else env
    agents = _agents(runtime)
    where = _where(env, agents)
    walls = _walls(where)
    per: Dict[Optional[str], Tuple[List[Dict[str, Any]], List[str]]] = {}
    for hid in (household_ids(env, agents) if walls else [None]):
        entries = [{k: v for k, v in e.items() if k != "source"} for e in listing(runtime, env, hid, where, agents)]
        recs = shown_to(names or [], hid) if walls else (names or [])
        per[hid] = (entries, for_services(recs, hw.load_excluded(hw.path(env, hid)), entries))
    from gateway import households
    first = per.get(None if not walls else households.FIRST) or ([], [])
    if speaker == "auto":
        speaker = _speaker_home(runtime, env) if walls else None
    spoken = per.get(speaker) if walls else first
    spoken = spoken if spoken is not None else ([], [])
    done: Dict[str, Any] = {"words": len(first[0]), "names": len(first[1])}
    if walls:
        done["households"] = len(per)
    homes_of_agents = {n: where.agent(n) or "" for n in sorted(agents)} if walls else {}
    extra = {"households": {h: {"words": e, "names": k} for h, (e, k) in per.items()},
             "agents": {n: h for n, h in homes_of_agents.items() if h}} if walls else {}
    digest = _digest([first, extra])

    if stt_send is None:
        from gateway import stt_host
        try:
            on = stt_host.settings(env) is not None
        except Exception:
            on = False
        stt_send = (lambda e, n: stt_host.send_words(e, env, names=n)) if on else None
    if stt_send is not None:                        # every time: a restarted container has nothing
        try:
            stt_send(*spoken)
            done["stt"] = True
        except Exception as e:
            done["stt"] = False
            if sent.get("stt") != "failed":
                logger.info("household words: the house speaker's speech-to-text did not take them (%s)", type(e).__name__)
            sent["stt"] = "failed"
        else:
            sent["stt"] = digest

    if sent.get("voice") != digest:
        if voice_write is None and runtime is not None:
            from gateway import voice_host
            voice_write = voice_host.VoiceHost(runtime).write_words
        try:
            done["voice"] = bool(voice_write(*first, **extra)) if voice_write else False
            if done["voice"]:                       # no voice service yet: try again next time
                sent["voice"] = digest
        except Exception as e:
            done["voice"] = False
            logger.info("household words: the voice service did not take them (%s)", type(e).__name__)

    if agent_volume is None and runtime is not None:
        agent_volume = lambda vol: runtime.runner.run(["docker", "volume", "inspect", vol]).returncode == 0  # noqa: E731
    written = []
    for name in (runtime.defined() if runtime is not None else []):
        own = (per.get(homes_of_agents.get(name) or "") or ([], [])) if walls else first
        body = json.dumps({"text": hw.agent_note(own[0])}, ensure_ascii=False)
        key = f"agent:{name}"
        if sent.get(key) == _digest(body):
            continue
        vol = f"logos-home-{name}"
        try:
            if agent_volume and not agent_volume(vol):   # `docker run -v` would make an empty one
                continue
            runtime.put(vol, AGENT_FILE, body, mode="0644")
            sent[key] = _digest(body)
            written.append(name)
        except Exception as e:
            logger.info("household words: %s's note was not written (%s)", name, type(e).__name__)
    done["agents"] = written
    # The speaker tests (7 Dec, gateway/speaker_tests.py): the wake word service's copy (and its clip test ending
    # when the time is up), and what each agent's plugins read. Never raises.
    try:
        from gateway import speaker_tests
        speaker_tests.write_wake_copy(env)
        from gateway import speaker_recordings
        speaker_recordings.collect(env)              # 31 Dec: the recorded commands, from speech-to-text's memory to disk
        tests_body = json.dumps(speaker_tests.for_agents(env))
        for name in (runtime.defined() if runtime is not None else []):
            key = f"tests:{name}"
            if sent.get(key) == _digest(tests_body):
                continue
            vol = f"logos-home-{name}"
            if agent_volume and not agent_volume(vol):
                continue
            runtime.put(vol, speaker_tests.AGENT_FILE, tests_body, mode="0644")
            sent[key] = _digest(tests_body)
        # Which accounts are agents (logos-group-follow reads it): a new agent is known to the others at once.
        from gateway import agent_runtime
        accounts_body = json.dumps({"agents": runtime.agent_accounts()}) if hasattr(runtime, "agent_accounts") else ""
        for name in (runtime.defined() if runtime is not None and accounts_body else []):
            key = f"accounts:{name}"
            if sent.get(key) == _digest(accounts_body):
                continue
            vol = f"logos-home-{name}"
            if agent_volume and not agent_volume(vol):
                continue
            runtime.put(vol, agent_runtime.AGENTS_FILE, accounts_body, mode="0644")
            sent[key] = _digest(accounts_body)
    except Exception as e:
        logger.info("household words: the speaker tests were not sent everywhere (%s)", type(e).__name__)
    return done


async def sync_now(app: Any) -> None:
    """Send the list now (one at a time); never raises."""
    async with app["household_words_lock"]:
        try:
            names = await asyncio.to_thread(known_names, app)
            done = await asyncio.to_thread(sync, _runtime(app), app["household_words_sent"], names=names)
            if done.get("agents") or done.get("voice"):
                logger.info("household words: %s words and %s names sent (voice notes: %s; agents: %s)", done["words"],
                            done["names"], "yes" if done.get("voice") else "no", ", ".join(done["agents"]) or "none")
        except Exception as e:
            logger.warning("household words: could not send them: %s", e)


# ── HTTP ─────────────────────────────────────────────────────────────────────────────────────

def _runtime(app: Any) -> Any:
    from gateway import agent_chat
    return agent_chat.runtime_of(app.get("sandbox_backend"))


def _signed_in(request: Any) -> Dict[str, str]:
    from aiohttp import web
    from gateway.dashboard_api import _user
    user = _user(request)
    if not user["id"]:
        raise web.HTTPUnauthorized()
    return user


def _home_of(app: Any, username: str) -> Optional[str]:
    from gateway import households
    runtime = _runtime(app)
    try:
        walls = households.homes(runtime.env if runtime is not None else os.environ, _agents(runtime))
    except Exception:
        return None
    return (walls or {}).get(username.lower()) if walls is not None else None


class NoHousehold(Exception):
    """Someone in no household (where there are households), or asking for one that is not theirs."""


def household_for(app: Any, user: Mapping[str, Any], asked: str = "") -> Dict[str, Any]:
    """Blocking: the list a request is about. ``{"id", "name", "choices"}``: ``id`` None with no households (the one
    list); else the signed-in person's household, or ``asked`` when they manage Logos or are its household admin.
    ``choices``: the households they may switch to (only when more than one). Raises NoHousehold."""
    from gateway import households
    from gateway.auth import rbac
    runtime = _runtime(app)
    env = runtime.env if runtime is not None else os.environ
    agents = _agents(runtime)
    where = _where(env, agents)
    if not _walls(where):
        return {"id": None, "name": "", "choices": [], "several": False}
    data = households.current(env, agents)
    ids = household_ids(env, agents)
    logos = rbac.is_logos_admin(user)
    manages = set(ids) if logos else set(rbac.household_admin_of(user))
    mine = where.person(user.get("username"))
    allowed = [h for h in ids if h == mine or h in manages]
    if asked:
        if asked not in allowed:
            raise NoHousehold("That is not your household's list.")
        hid = asked
    elif mine:
        hid = mine
    elif logos and ids:                                      # whoever manages Logos, in no household: the first
        hid = ids[0]
    else:
        raise NoHousehold("You are not in a household, so there are no household words to see.")
    return {"id": hid, "name": households.household_name(data, hid), "several": len(ids) > 1,
            "choices": [{"id": h, "name": households.household_name(data, h)} for h in allowed] if len(allowed) > 1 else []}


async def _household(request: Any, user: Mapping[str, Any]) -> Dict[str, Any]:
    from aiohttp import web
    asked = str(request.query.get("household") or "")[:24]
    try:
        return await asyncio.to_thread(household_for, request.app, user, asked)
    except NoHousehold as e:
        raise web.HTTPForbidden(text=json.dumps({"error": "no_household", "message": str(e)}), content_type="application/json")


def _env_of(app: Any) -> Mapping[str, str]:
    runtime = _runtime(app)
    return runtime.env if runtime is not None else os.environ


def _names_view(app: Any, username: str, hid: Optional[str] = None) -> Dict[str, Any]:
    """Blocking: the names one household sees (with no households, everyone's), in use and left out."""
    env = _env_of(app)
    recs = shown_to(known_names(app), hid if hid is not None else _home_of(app, username))
    file = hw.path(env, hid)
    excluded = hw.load_excluded(file)
    entries = hw.load(file)
    used = set(map(hw._key, for_services(recs, excluded, entries)))
    row = lambda r: {"name": r["name"], "from": r["from"]}  # noqa: E731
    return {"names": [row(r) for r in recs if hw._key(r["name"]) in used],
            "left_out": [row(r) for r in recs if _left_out(r["name"], excluded)]}


def _about(home: Mapping[str, Any]) -> Dict[str, Any]:
    """What the page says about whose list it is (nothing with no households)."""
    return ({"household": home["id"], "household_name": home["name"], "households": home["choices"],
             "several": home["several"]} if home["id"] else {})


async def handle_get(request: Any) -> Any:
    from aiohttp import web
    user = _signed_in(request)
    home = await _household(request, user)
    words = await asyncio.to_thread(listing, _runtime(request.app), None, home["id"])
    view = await asyncio.to_thread(_names_view, request.app, user["username"], home["id"])
    return web.json_response({"words": words, "max": hw.MAX_WORDS, **_about(home),
                              "names": {"count": len(view["names"]), "left_out": len(view["left_out"])}})


async def handle_names(request: Any) -> Any:
    from aiohttp import web
    user = _signed_in(request)
    home = await _household(request, user)
    return web.json_response(await asyncio.to_thread(_names_view, request.app, user["username"], home["id"]))


async def handle_leave_out(request: Any) -> Any:
    """``{name, leave_out}``: a name known automatically is no longer used (or is again)."""
    from aiohttp import web
    user = _signed_in(request)
    try:
        body = await request.json()
        name, leave = hw._text(body["name"], hw.MAX_LEN).strip(), bool(body.get("leave_out", True))
    except (ValueError, KeyError, TypeError):
        return web.json_response({"error": "bad_request", "message": "Say which name."}, status=400)
    if not name:
        return web.json_response({"error": "bad_request", "message": "Say which name."}, status=400)
    home = await _household(request, user)
    env = _env_of(request.app)

    def change() -> Dict[str, Any]:
        file = hw.path(env, home["id"])
        excluded = [x for x in hw.load_excluded(file) if hw._key(x) != hw._key(name)]
        if leave:
            excluded.insert(0, name)
        hw.save(file, hw.load(file), excluded[:hw.MAX_EXCLUDED])
        return _names_view(request.app, user["username"], home["id"])

    out = await asyncio.to_thread(change)
    _audit(user, "household_names_changed", {"left_out": len(out["left_out"]), "household": home["id"] or ""})
    _sync_soon(request.app)
    return web.json_response(out)


def fix(saved: List[Dict[str, Any]], heard: str, word: str, automatic: Sequence[Mapping[str, Any]] = ()) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """``saved`` with ``heard`` written as ``word`` from now on, and what Undo needs: ``{created, moved_from}``.
    ``heard`` leaves any other word's "heard as" (the newest choice wins). Raises ValueError with what to say."""
    heard, word = hw._text(heard, hw.MAX_LEN).strip(" ,.;:!?\"“”«»"), hw._text(word, hw.MAX_LEN).strip()
    if not heard or not word:
        raise ValueError("Write the word as it should be.")
    if len(heard.split()) > 3:
        raise ValueError("A word or two at a time.")
    if hw._key(heard) == hw._key(word):
        raise ValueError("That is how it was written already." if heard == word else
                         "Only its capitals change: speech-to-text writes names with their capitals.")
    if any(hw._key(e["word"]) == hw._key(heard) for e in saved) or any(hw._key(e["word"]) == hw._key(heard) for e in automatic):
        raise ValueError(f"“{heard}” is a household word itself, so it is never changed.")
    out = [dict(e, heard_as=list(e.get("heard_as") or [])) for e in saved]
    moved_from = ""
    for e in out:
        if hw._key(e["word"]) != hw._key(word) and any(hw._key(h) == hw._key(heard) for h in e["heard_as"]):
            e["heard_as"] = [h for h in e["heard_as"] if hw._key(h) != hw._key(heard)]
            moved_from = e["word"]
    target = next((e for e in out if hw._key(e["word"]) == hw._key(word)), None)
    created = target is None
    if created:
        if len(out) >= hw.MAX_WORDS:
            raise ValueError(f"The list is full ({hw.MAX_WORDS} words): remove one in Settings › Household words first.")
        auto = next((a["word"] for a in automatic if hw._key(a["word"]) == hw._key(word)), None)
        target = {"word": auto or word, "heard_as": []}
        out.insert(0, target)
    if any(hw._key(h) == hw._key(heard) for h in target["heard_as"]):
        return out, {"created": False, "moved_from": "", "already": True, "word": target["word"]}
    if len(target["heard_as"]) >= hw.MAX_HEARD:
        raise ValueError(f"{target['word']} has {hw.MAX_HEARD} already: edit it in Settings › Household words.")
    target["heard_as"].append(heard)
    return out, {"created": created, "moved_from": moved_from, "word": target["word"]}


def unfix(saved: List[Dict[str, Any]], heard: str, word: str, created: bool = False, moved_from: str = "") -> List[Dict[str, Any]]:
    """Undo :func:`fix`: ``heard`` off the word again (the word gone if it was added for it and has nothing
    else), back on the word it was taken from."""
    out = []
    for e in saved:
        e = dict(e, heard_as=list(e.get("heard_as") or []))
        if hw._key(e["word"]) == hw._key(word):
            e["heard_as"] = [h for h in e["heard_as"] if hw._key(h) != hw._key(heard)]
            if created and not e["heard_as"] and not e.get("note"):
                continue
        elif moved_from and hw._key(e["word"]) == hw._key(moved_from) and not any(hw._key(h) == hw._key(heard) for h in e["heard_as"]):
            e["heard_as"].append(heard)
        out.append(e)
    return out


async def handle_fix(request: Any) -> Any:
    from aiohttp import web
    user = _signed_in(request)
    try:
        body = await request.json()
        heard, word = str(body["heard"]), str(body["word"])
    except (ValueError, KeyError, TypeError):
        return web.json_response({"error": "bad_request", "message": "Say what was heard and how it is written."}, status=400)
    home = await _household(request, user)
    runtime = _runtime(request.app)
    env = runtime.env if runtime is not None else os.environ

    def change() -> Dict[str, Any]:
        file = hw.path(env, home["id"])
        automatic = auto(runtime, home["id"])
        if body.get("undo"):
            hw.save(file, keepable(unfix(hw.load(file), heard, word, bool(body.get("created")), str(body.get("moved_from") or "")), automatic))
            return {"undone": True}
        saved, undo = fix(hw.load(file), heard, word, automatic)
        hw.save(file, keepable(saved, automatic))
        return undo

    try:
        out = await asyncio.to_thread(change)
    except ValueError as e:
        return web.json_response({"error": "refused", "message": str(e)}, status=400)
    _audit(user, "household_words_changed", {"fix": "undo" if body.get("undo") else "always", "household": home["id"] or ""})
    _sync_soon(request.app)
    return web.json_response(out)


def _audit(user: Mapping[str, str], what: str, metadata: Mapping[str, Any]) -> None:
    try:
        import gateway.auth.db as auth_db
        auth_db.write_audit_log(user["id"] or None, what, target_type="settings", target_id="household-words",
                                metadata=dict(metadata))
    except Exception:
        pass


def _sync_soon(app: Any) -> None:
    task = asyncio.create_task(sync_now(app))       # at once, not in a minute
    _TASKS.add(task)
    task.add_done_callback(_TASKS.discard)


async def handle_put(request: Any) -> Any:
    from aiohttp import web
    user = _signed_in(request)
    try:
        body = await request.json()
        raw = body["words"]
    except (ValueError, KeyError, TypeError):
        return web.json_response({"error": "bad_request", "message": "Send the list as words."}, status=400)
    if not isinstance(raw, list) or len(raw) > hw.MAX_WORDS:
        return web.json_response({"error": "too_many", "message": f"{hw.MAX_WORDS} words at most."}, status=400)
    home = await _household(request, user)
    runtime = _runtime(request.app)
    env = runtime.env if runtime is not None else os.environ

    def save() -> List[Dict[str, Any]]:
        automatic = auto(runtime, home["id"])
        file = hw.path(env, home["id"])
        hw.save(file, keepable(raw, automatic))
        return hw.merged(hw.load(file), automatic)

    words = await asyncio.to_thread(save)
    _audit(user, "household_words_changed", {"words": len(words), "household": home["id"] or ""})
    request.app["household_names"].clear()                  # worked out again with the next sync
    _sync_soon(request.app)
    return web.json_response({"words": words, "max": hw.MAX_WORDS, **_about(home)})


def register(app: Any) -> None:
    from gateway.auth.middleware import require_csrf
    app["household_words_sent"] = {}             # what each place last got (sync)
    app["household_words_lock"] = asyncio.Lock()
    app["household_names"] = {}                  # the names known automatically, in memory only (known_names)
    app.router.add_get(PATH, handle_get)
    app.router.add_put(PATH, require_csrf(handle_put))
    app.router.add_post(PATH + "/fix", require_csrf(handle_fix))
    app.router.add_get(PATH + "/names", handle_names)
    app.router.add_post(PATH + "/names", require_csrf(handle_leave_out))

    async def _start(_app: Any) -> None:
        async def _loop() -> None:
            await asyncio.sleep(20)                     # after the boot's own work
            while True:
                await sync_now(_app)
                await asyncio.sleep(INTERVAL_S)
        _app["household_words_loop"] = asyncio.create_task(_loop())

    async def _stop(_app: Any) -> None:
        task = _app.get("household_words_loop")
        if task:
            task.cancel()

    app.on_startup.append(_start)
    app.on_cleanup.append(_stop)
